"""Ejecuta órdenes de extracción y guarda el JSON crudo (capa A) en ``extractions``.

    orden ─▶ evidencia (fase 01) ─▶ DeterministicExtractor ─▶ validación del contrato ─▶ extractions
                                                         └─▶ Storage: extractions/<TAG>/rev<N>/<job_id>.lecturas.json
                                                                                                  .traza.txt

* El JSON crudo se valida contra la capa A (``core/contrato/capas``) ANTES de guardarse: si no cumple, la orden
  falla con SCHEMA_VIOLATION y no se escribe nada en ``extractions`` (la copia en Storage queda para mirar qué salió).
* Ids deterministas (uuid5 de la orden): repetir una orden no duplica filas ni cambia la que ya hay.
* Una sola extracción vigente por equipo y revisión: al guardar una nueva, las anteriores (EXTRACTED o INFERRED, de
  antes o de la misma hora) pasan a SUPERSEDED. La inferencia (fase 03) solo lee las vigentes.

Viene de hack-tc03: ``extract/worker.py`` (``run_job`` y ``save_extraction``) sin la cola: la reserva con lease, los
reintentos, ``extraction_attempts`` y ``DEAD_LETTER`` son del orquestador, que llega al final. Aquí cada orden se
ejecuta una vez y su fallo se informa.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from vellum.core.almacen import Almacen
from vellum.core.contrato.capas import readings_sha256, validate_readings
from vellum.core.contrato.capas.lecturas import required_missing

from .evidencia import cargar_evidencia, job_doc_ids

BUCKET = "extractions"
SUPERSEDABLE = ("EXTRACTED", "INFERRED")     # estados que una extracción más nueva deja atrás


class ExtractionError(Exception):
    """error_type: SCHEMA_VIOLATION · MISSING_REQUIRED · PREPROC_MISSING · NO_PROFILE · ERROR (cualquier otro fallo)"""

    def __init__(self, error_type: str, detail: str):
        super().__init__(f"{error_type}: {detail}")
        self.error_type, self.detail = error_type, detail


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _ts(v) -> datetime:
    """Fecha comparable: el almacén local devuelve texto ISO; Postgres y las filas recién hechas, datetime."""
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    if not v:
        return datetime.min.replace(tzinfo=timezone.utc)
    d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _uuid(*parts: object) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "|".join(str(p) for p in parts)))


def extraction_id(job: dict) -> str:
    return _uuid(job["job_id"], "extraction")


def raw_paths(job: dict) -> tuple[str, str]:
    """Claves en el bucket extractions del JSON crudo y de la traza del extractor."""
    base = f"{job['tag']}/rev{job['rev']}/{job['job_id']}"
    return base + ".lecturas.json", base + ".traza.txt"


def vigentes(db: Almacen, tags: list[str] | None = None) -> list[dict]:
    """La extracción vigente de cada equipo y revisión: la más nueva que no esté SUPERSEDED."""
    best: dict[tuple, dict] = {}
    for r in db.leer("extractions", **({"en": {"tag": tags}} if tags else {})):
        if r.get("status") == "SUPERSEDED":
            continue
        k = (r.get("equipment_id") or r["tag"], int(r.get("rev") or 0))
        if k not in best or _ts(r.get("created_at")) > _ts(best[k].get("created_at")):
            best[k] = r
    return list(best.values())


def documentos_de(extraccion: dict) -> set[str]:
    """Los documentos que leyó de verdad una extracción: los de su orden (guardados en el JSON crudo) que tenían
    páginas. Uno sin páginas al extraer queda en el JSON con ``data_alert`` nulo (``cargar_evidencia`` la deduce de
    sus páginas); así se reconocen también las extracciones de antes de que las órdenes dejaran fuera los documentos
    sin preprocesar."""
    return {d["doc_id"] for d in ((extraccion.get("payload") or {}).get("documents") or [])
            if d.get("doc_id") and d.get("data_alert") is not None}


def pendientes(db: Almacen, jobs: list[dict], todas: bool = False) -> list[dict]:
    """Órdenes que hay que ejecutar: por defecto, las de un GA preprocesado cuyo equipo y revisión no tienen extracción
    vigente o la tienen con otros documentos (llegó o se preprocesó una hoja de datos, un VESOR…: hay evidencia nueva).
    Subir la versión del extractor no reextrae todo solo: es una decisión, ``todas``. Con ``todas``, las que aún no
    tienen su extracción (otra versión, otros documentos)."""
    hechas = {r["extraction_id"] for r in db.leer("extractions", ["extraction_id"],
                                                    en={"extraction_id": [extraction_id(j) for j in jobs]})}
    vigente = {(r.get("equipment_id"), int(r.get("rev") or 0)): r for r in vigentes(db)}
    out = []
    for j in jobs:
        if extraction_id(j) in hechas or j.get("ga_status") != "PREPROCESSED":
            continue
        v = vigente.get((j["equipment_id"], int(j["rev"] or 0)))
        if not todas and v is not None and documentos_de(v) == set(job_doc_ids(j)):
            continue
        out.append(j)
    return out


def extract_job(db: Almacen, job: dict, extractor, *, write: bool = True) -> tuple[dict, list[str], list[str]]:
    """Ejecuta una orden. Devuelve (fila de extractions, traza, obligatorios que faltan). Con ``write`` sube el JSON crudo y la traza a
    Storage y guarda la fila (y deja SUPERSEDED las anteriores del mismo equipo y revisión). ExtractionError si la
    orden no se puede extraer."""
    prof = db.leer("processing_profiles", igual={"profile_id": job["profile_id"]})
    if not prof:
        raise ExtractionError("NO_PROFILE", f"no existe el perfil {job['profile_id']} en processing_profiles")
    profile = prof[0]
    ev = cargar_evidencia(db, job)
    if not ev.pages_of(job["ga_doc_id"]):
        raise ExtractionError("PREPROC_MISSING", f"sin páginas preprocesadas ({job.get('preproc_version')}) del GA")
    eq = db.leer("equipment", igual={"equipment_id": job["equipment_id"]})
    payload, trace = extractor.extract(ev, profile, eq[0] if eq else None)
    json_path, trace_path = raw_paths(job)
    if write:
        _subir_texto(db, json_path, json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str),
                     "application/json")
        _subir_texto(db, trace_path, "\n".join(trace), "text/plain")
    errs = validate_readings(payload)
    if errs:
        raise ExtractionError("SCHEMA_VIOLATION", "; ".join(errs[:20]))
    if len(payload["readings"]) <= 1:
        raise ExtractionError("MISSING_REQUIRED", "el extractor solo ha leído el TAG")
    missing = required_missing(payload, profile.get("required_fields") or [])
    confs = [r["conf"] for r in payload["readings"]]
    row = {
        "extraction_id": extraction_id(job), "job_id": job["job_id"], "attempt_id": None,
        "equipment_id": job["equipment_id"], "tag": job["tag"], "rev": job["rev"], "profile_id": job["profile_id"],
        "extractor_version": extractor.version, "schema_version": payload["schema"],
        "class_seen": payload.get("class_seen"), "payload": payload, "json_path": json_path,
        "json_sha256": readings_sha256(payload), "n_fields": len(payload["readings"]),
        "n_required_missing": len(missing), "overall_confidence_raw": round(sum(confs) / len(confs), 3),
        "status": "EXTRACTED", "created_at": now_utc(),
    }
    if write:
        save_extraction(db, row)
    return row, trace, missing


def _subir_texto(db: Almacen, clave: str, texto: str, tipo: str) -> None:
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / Path(clave).name
        p.write_text(texto, encoding="utf-8")
        db.subir(BUCKET, clave, p, tipo)


def save_extraction(db: Almacen, row: dict) -> None:
    """Guarda la extracción (si ya existe, la deja como está) y pasa a SUPERSEDED las anteriores del mismo equipo y
    revisión, todo en una transacción."""
    with db.transaccion():
        db.guardar("extractions", [row], "extraction_id")
        old = [r for r in db.leer("extractions", ["extraction_id", "status", "created_at"],
                                  igual={"equipment_id": row["equipment_id"], "rev": row["rev"]})
               if r["extraction_id"] != row["extraction_id"] and r.get("status") in SUPERSEDABLE
               and _ts(r.get("created_at")) <= _ts(row["created_at"])]
        db.actualizar("extractions", [{"extraction_id": r["extraction_id"], "status": "SUPERSEDED"} for r in old],
                      "extraction_id")


def run(db: Almacen, jobs: list[dict], extractor, *, write: bool = True, verbose: bool = True) -> list[dict]:
    """Ejecuta las órdenes dadas, una a una. Una que falla no para las demás: queda en el resultado con su error."""
    done: list[dict] = []
    for job in jobs:
        try:
            row, _, missing = extract_job(db, job, extractor, write=write)
            r = {"job_id": job["job_id"], "tag": job["tag"], "rev": job["rev"], "status": "EXTRACTED",
                 "extraction_id": row["extraction_id"], "n_readings": row["n_fields"], "missing": missing,
                 "warnings": job.get("warnings") or []}
        except Exception as e:  # noqa: BLE001 — se informa y se sigue con la siguiente orden
            err = e if isinstance(e, ExtractionError) else ExtractionError("ERROR", f"{type(e).__name__}: {e}")
            r = {"job_id": job["job_id"], "tag": job["tag"], "rev": job["rev"], "status": "FAILED",
                 "error_type": err.error_type, "error": err.detail[:2000]}
        if verbose:
            tail = (f"{r['n_readings']} lecturas · faltan {len(r['missing'])} {r['missing'][:3]}"
                    if r["status"] == "EXTRACTED" else f"{r['error_type']}: {r['error'][:160]}")
            print(f"   {r['tag']:10} rev{r['rev']} → {r['status']:9} {tail}")
        done.append(r)
    return done


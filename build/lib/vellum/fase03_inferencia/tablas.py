"""El resolutor sobre las tablas: lee el JSON crudo y lo que dejó la fase 01, y escribe el JSON definitivo.

No vuelve al PDF: todo lo que necesita está en la ingesta (fase 01) y en la extracción (fase 02).

=====================  ================================================================================
Lee                    Para qué
=====================  ================================================================================
extractions            el JSON crudo (capa A, ``payload``) y su hash; y el de la otra revisión del mismo
                       equipo (herencia en los dos sentidos, grado D)
pages                  calidad de cada hoja: aviso de datos no garantizados
page_regions           notas (NOTES), vistas en planta (VIEW_PLAN) y tablas
text_spans             texto de las notas → plantillas de reglas; ángulos junto a las marcas
detected_tables        tablas de boquillas (NOZZLE_SCHEDULE)
table_cells            sus celdas: tamaño, clase, proyección y orientación que faltan
page_tiles             la tesela de cada evidencia (recorte en las preguntas)
validated_extractions  la revisión anterior del mismo equipo (arrastre de lo leído)
equipment              clase y tipo de soporte del maestro de equipos (mandan sobre lo visto)
processing_profiles    ``required_fields`` del perfil (n_required_missing)
inference_rules        reglas de proyecto APPROVED (solo si se pide un proyecto)
=====================  ================================================================================

Las 6 tablas de la ingesta se leen por ``doc_id`` de los documentos del JSON crudo (``resolutor.contexto_silver``):
hay documentos compartidos entre revisiones (el HDM sin revisión).

=====================  ================================================================================
Escribe                Qué
=====================  ================================================================================
validated_extractions  1 fila: el JSON definitivo (versión 0) y los recuentos por origen
extracted_fields       1 fila: esa versión desglosada (``fields``), con los veredictos del juez y las preguntas
review_questions       las preguntas mínimas para ingeniería (y la consulta técnica al cliente)
extractions            ``status`` = INFERRED (y SUPERSEDED en las extracciones anteriores del equipo y revisión)
=====================  ================================================================================

Todo en una transacción. Lo que viene de un plano es dato, nunca instrucción: el texto de las notas solo pasa por las
plantillas de ``reglas.notas`` (expresiones regulares) y, si hay juez, va citado como dato.

Viene de hack-tc03: ``ga2model/resolve/silver.py`` (``run_extraction``) sobre ``core/almacen`` en vez del ``store`` de
Databricks. ``answer_questions`` (contestar preguntas → modified_extractions) es el bucle de revisión y no se migra
aquí; las funciones que usa siguen en ``resolutor.preguntas``.
"""
from __future__ import annotations

import datetime as dt
from typing import Iterable

from vellum.core.almacen import Almacen
from vellum.core.contrato import esquema as S
from vellum.core.contrato.capas import model_sha256
from vellum.core.contrato.capas.compat import to_equipment_model
from vellum.core.contrato.capas.desglose import extracted_fields_row

from .filas import validated_extraction_row
from .resolutor.contexto_silver import SilverContext
from .resolutor.preguntas import question_rows
from .resolutor.proceso import ResolveResult, resolve

EX_COLS = ["extraction_id", "equipment_id", "tag", "rev", "status", "created_at", "profile_id"]
CERRADOS = ("APPROVED", "REJECTED", "SUPERSEDED")


def _bbox(r: dict) -> tuple[float, float, float, float]:
    b = r.get("bbox_pt") or {}
    return (float(b.get("x0") or 0), float(b.get("y0") or 0), float(b.get("x1") or 0), float(b.get("y1") or 0))


def _ts(v) -> dt.datetime:
    """Fecha comparable: el almacén local devuelve texto ISO; Postgres, datetime."""
    if isinstance(v, dt.datetime):
        return v if v.tzinfo else v.replace(tzinfo=dt.timezone.utc)
    if not v:
        return dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    d = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


def notes_text(regions: Iterable[dict], spans: Iterable[dict]) -> list[tuple[str, str, bool]]:
    """Texto de cada bloque NOTES en orden de lectura: [(doc_id, texto, leído_por_ocr)].

    Las líneas se forman juntando los fragmentos con la misma altura (tolerancia: media letra) y ordenándolos de
    izquierda a derecha; las líneas, de arriba abajo. Se descarta el texto invisible (texto fantasma de la capa
    del PDF). El texto reparado u OCR se marca para que sus reglas salgan como no garantizadas."""
    regs = {r["region_id"]: r for r in regions if (r.get("region_type") or "").upper() == "NOTES"}
    by: dict[str, list[dict]] = {}
    for s in spans:
        if s.get("region_id") in regs and s.get("is_visible") is not False and (s.get("text") or s.get("text_raw")):
            by.setdefault(s["region_id"], []).append(s)
    out = []
    for rid, ss in sorted(by.items(), key=lambda kv: (regs[kv[0]].get("doc_id") or "", _bbox(regs[kv[0]])[1])):
        rot = int(regs[rid].get("rotation") or 0) % 180 == 90
        key = (lambda s: (_bbox(s)[0], _bbox(s)[1])) if rot else (lambda s: (_bbox(s)[1], _bbox(s)[0]))
        ss.sort(key=key)
        lines: list[list[dict]] = []
        for s in ss:
            y = key(s)[0]
            tol = max(2.0, 0.5 * float(s.get("font_size") or 6.0))
            if lines and abs(key(lines[-1][0])[0] - y) <= tol:
                lines[-1].append(s)
            else:
                lines.append([s])
        text = "\n".join(" ".join(str(x.get("text") or x.get("text_raw")).strip()
                                  for x in sorted(ln, key=lambda s: key(s)[1])) for ln in lines)
        ocr = any((x.get("decode_method") or "NONE") != "NONE" or x.get("source") == "AZURE_DI" for x in ss)
        out.append((regs[rid].get("doc_id") or "", text, ocr))
    return out


def notes_for(db: Almacen, tag: str, rev: int) -> list[tuple[str, str, bool]]:
    """Notas del equipo y revisión cuando los documentos del JSON crudo no traen ninguna (por TAG y revisión)."""
    regions = db.leer("page_regions", igual={"tag": tag, "rev": rev, "region_type": "NOTES"}, orden=["region_id"])
    if not regions:
        return []
    spans = db.leer("text_spans", igual={"tag": tag, "rev": rev}, en={"region_id": [r["region_id"] for r in regions]},
                    orden=["span_id"])
    return notes_text(regions, spans)


def previous_model(db: Almacen, equipment_id: str | None, tag: str, rev: int) -> S.EquipmentModel | None:
    """JSON definitivo vigente de la revisión anterior del mismo equipo (para arrastrar lo leído)."""
    rows = db.leer("validated_extractions", ["validated_extraction_id", "equipment_id", "rev", "status", "created_at"],
                   igual={"tag": tag})
    if equipment_id:
        rows = [r for r in rows if r.get("equipment_id") in (equipment_id, None)]
    rows = [r for r in rows if (r.get("rev") or 0) < rev and r.get("status") not in ("REJECTED", "SUPERSEDED")]
    if not rows:
        return None
    best = max(rows, key=lambda r: (r.get("rev") or 0, _ts(r.get("created_at"))))
    payload = db.leer("validated_extractions", ["payload"],
                      igual={"validated_extraction_id": best["validated_extraction_id"]})[0]["payload"]
    try:
        return to_equipment_model(payload)
    except Exception:  # un JSON antiguo que ya no valida no impide resolver el nuevo
        return None


def latest_extractions(db: Almacen, *, equipment_id: str | None = None, tag: str | None = None) -> list[dict]:
    """La extracción vigente de cada equipo y revisión (sin ``payload``): la más nueva que no esté SUPERSEDED. Si el
    extractor sube de versión y deja dos, la inferencia nunca lee la vieja."""
    filtro = {"equipment_id": equipment_id} if equipment_id else ({"tag": tag} if tag else {})
    best: dict[tuple, dict] = {}
    for r in db.leer("extractions", EX_COLS, igual=filtro or None):
        if r.get("status") == "SUPERSEDED":
            continue
        k = (r.get("equipment_id") or r["tag"], int(r.get("rev") or 0))
        if k not in best or _ts(r.get("created_at")) > _ts(best[k].get("created_at")):
            best[k] = r
    return list(best.values())


def _mismo_equipo(db: Almacen, ex: dict) -> list[dict]:
    return latest_extractions(db, equipment_id=ex.get("equipment_id"), tag=None if ex.get("equipment_id") else ex["tag"])


def other_revision(db: Almacen, ex: dict, rev: int) -> dict | None:
    """JSON crudo vigente de otra revisión del mismo equipo: la anterior más cercana o, si no hay, la siguiente."""
    same = [r for r in _mismo_equipo(db, ex) if int(r.get("rev") or 0) != rev]
    if not same:
        return None
    prev = [r for r in same if int(r.get("rev") or 0) < rev]
    pick = max(prev, key=lambda r: int(r.get("rev") or 0)) if prev else min(same, key=lambda r: int(r.get("rev") or 0))
    return db.leer("extractions", ["payload"], igual={"extraction_id": pick["extraction_id"]})[0]["payload"]


def equipment_row(db: Almacen, ex: dict, tag: str) -> dict | None:
    rows = db.leer("equipment", igual={"equipment_id": ex["equipment_id"]}) if ex.get("equipment_id") else []
    rows = rows or db.leer("equipment", igual={"tag": tag})
    return rows[0] if rows else None


def _supersede(db: Almacen, ex: dict, rev: int, keep: str | None = None) -> list[str]:
    """Pasa a SUPERSEDED las extracciones anteriores del mismo equipo y revisión, los JSON definitivos abiertos que
    salen de ellas o de esta misma extracción (resolverla otra vez deja uno solo vigente) y sus preguntas abiertas.
    ``keep``: el JSON definitivo que se va a escribir (si ya existía igual, se queda como está)."""
    # Las anteriores, también las que ya están SUPERSEDED: la fase 02 deja así la vieja al guardar la nueva, y su JSON
    # definitivo y sus preguntas seguían abiertos (29/11: BF-V-0016 con dos JSON VALIDATED por revisión).
    previas = [r for r in db.leer("extractions", EX_COLS,
                                  igual={"equipment_id": ex["equipment_id"]} if ex.get("equipment_id") else {"tag": ex["tag"]})
               if int(r.get("rev") or 0) == rev and r["extraction_id"] != ex["extraction_id"]
               and _ts(r.get("created_at")) <= _ts(ex.get("created_at"))]
    olds = [r for r in previas if r.get("status") != "SUPERSEDED"]
    db.actualizar("extractions", [{"extraction_id": r["extraction_id"], "status": "SUPERSEDED"} for r in olds],
                  "extraction_id")
    vx = [v for v in db.leer("validated_extractions", ["validated_extraction_id", "status"],
                             en={"extraction_id": [r["extraction_id"] for r in previas] + [ex["extraction_id"]]})
          if v["validated_extraction_id"] != keep]
    abiertos = [v["validated_extraction_id"] for v in vx if v.get("status") not in CERRADOS]
    db.actualizar("validated_extractions", [{"validated_extraction_id": v, "status": "SUPERSEDED"} for v in abiertos],
                  "validated_extraction_id")
    preguntas = db.leer("review_questions", ["question_id"], igual={"status": "OPEN"},
                        en={"validated_extraction_id": [v["validated_extraction_id"] for v in vx]})
    db.actualizar("review_questions", [{"question_id": q["question_id"], "status": "SUPERSEDED"} for q in preguntas],
                  "question_id")
    return [r["extraction_id"] for r in olds]


def run_extraction(db: Almacen, extraction_id: str, *, judge=None, write: bool = True, now: str | None = None,
                   project_id: str | None = None) -> tuple[ResolveResult, dict, dict]:
    """Resuelve una fila de extractions. Devuelve (resultado, fila validated_extractions, fila extracted_fields) y,
    con ``write``, escribe también las preguntas (review_questions), marca la extracción como INFERRED y las
    anteriores del mismo equipo y revisión como SUPERSEDED. Se niega a resolver una extracción que ya tiene otra más
    nueva. ``project_id`` activa las reglas de proyecto APPROVED de inference_rules."""
    rows = db.leer("extractions", igual={"extraction_id": extraction_id})
    if not rows:
        raise KeyError(f"extractions: no existe {extraction_id}")
    ex = rows[0]
    readings = ex["payload"]
    tag, rev = readings["tag"], int(readings["rev"])
    if ex.get("status") == "SUPERSEDED":
        raise ValueError(f"{extraction_id} está SUPERSEDED: hay una extracción más nueva de {tag} rev {rev}")
    newer = [r for r in _mismo_equipo(db, ex) if int(r.get("rev") or 0) == rev and r["extraction_id"] != extraction_id]
    if newer:
        raise ValueError(f"{extraction_id} no es la extracción vigente de {tag} rev {rev} "
                         f"(la vigente es {newer[0]['extraction_id']})")
    created = now or dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    silver = SilverContext.load(db, {d.get("doc_id") for d in readings.get("documents", [])})
    notes = silver.notes() or notes_for(db, tag, rev)
    prof = db.leer("processing_profiles", igual={"profile_id": ex.get("profile_id") or readings.get("profile_id")})
    required = (prof[0].get("required_fields") if prof else None) or None
    rules = db.leer("inference_rules", igual={"status": "APPROVED"}) if project_id else None
    res = resolve(readings, notes=[(d, t) for d, t, _o in notes],
                  prev=previous_model(db, ex.get("equipment_id"), tag, rev), extraction_ids=[extraction_id],
                  as_of=created, judge=judge, project_rules=rules, project_id=project_id,
                  equipment=equipment_row(db, ex, tag), other=other_revision(db, ex, rev), silver=silver)
    res.silver = silver
    if any(o for _d, _t, o in notes):
        res.model["issues"].append({"code": "DATA_ALERT", "severity": "INFO", "component": None, "param": None,
                                    "message": "Notas del plano leídas de texto reparado u OCR: las reglas que salen "
                                               "de ellas no están garantizadas"})
        res.model_sha256 = model_sha256(res.model)
    vrow = validated_extraction_row(res, extraction_id=extraction_id, equipment_id=ex.get("equipment_id"),
                                    created_at=created, required_fields=required,
                                    judge_model=next((v["model"] for v in res.judge if v.get("model")), None))
    vid = vrow["validated_extraction_id"]
    qrows = question_rows(res.questions, validated_extraction_id=vid, modification_id=None,
                          equipment_id=ex.get("equipment_id"), tag=tag, rev=rev, created_at=created)
    qids = {p: q["question_id"] for q in qrows for p in q["field_paths"]}
    frow = extracted_fields_row(res.model, readings, json_id=vid, source_table="VALIDATED",
                                validated_extraction_id=vid, equipment_id=ex.get("equipment_id"), created_at=created,
                                verdicts=res.judge, question_ids=qids)
    if write:
        if res.errors:
            raise ValueError("el JSON definitivo no cumple el contrato; no se escribe: " + "; ".join(res.errors[:5]))
        cuando = _ts(created)            # timestamptz: las filas llevan la fecha; el JSON, el texto ISO (inputs.as_of)
        with db.transaccion():
            _supersede(db, ex, rev, keep=vid)
            db.guardar("validated_extractions", [{**vrow, "created_at": cuando}], "validated_extraction_id")
            db.guardar("extracted_fields", [{**frow, "created_at": cuando}], "json_id")
            if qrows:
                db.guardar("review_questions", [{**q, "created_at": cuando} for q in qrows], "question_id")
            db.actualizar("extractions", [{"extraction_id": extraction_id, "status": res.status}], "extraction_id")
    res.question_rows = qrows
    return res, vrow, frow


def pendientes(db: Almacen, tags: list[str] | None = None, reprocess: bool = False) -> list[dict]:
    """Extracciones vigentes por resolver (sin ``payload``): las que aún no tienen JSON definitivo abierto o, con
    ``reprocess``, todas las vigentes (cuando cambia el resolutor)."""
    vig = [r for r in latest_extractions(db) if not tags or r["tag"] in tags]
    if not reprocess:
        hechas = {v["extraction_id"] for v in db.leer("validated_extractions", ["extraction_id", "status"],
                                                        en={"extraction_id": [r["extraction_id"] for r in vig]})
                  if v.get("status") != "SUPERSEDED"}
        vig = [r for r in vig if r["extraction_id"] not in hechas]
    return sorted(vig, key=lambda r: (r["tag"], int(r.get("rev") or 0)))

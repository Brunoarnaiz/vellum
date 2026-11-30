"""Las cinco etapas del worker: qué hay pendiente en cada una (``planificar``) y cómo se hace una orden (``ejecutar``).

| Etapa | Unidad | Pendiente | Qué ejecuta |
|---|---|---|---|
| PREPROCESS | equipo (TAG) | PDF en UPLOADED, MEASURED o FAILED | ``ingesta preprocess --tag`` (fase 01) |
| CLASSIFY | equipo (TAG) | documentos preprocesados sin ``doc_type`` | ``ingesta classify --tag`` (fase 01, solo reglas) |
| EXTRACT | equipo y revisión del GA | órdenes de la fase 02 sin extracción | ``extraccion.run`` de esa orden (fase 02) |
| INFER | extracción vigente | sin JSON definitivo abierto | ``tablas.run_extraction`` (fase 03, sin juez) |
| IFC | versión del JSON | sin artefacto validado de este motor | ``procesar`` del tramo IFC y refresco de ``ifc_models`` |

La fase 01 se llama por su CLI (con su parser, así recibe los valores por defecto de cualquier opción nueva) y las
demás por su API. Ninguna llama a modelos de pago: sin visión, sin clasificación con LLM y sin juez. Antes de
ejecutar, cada etapa vuelve a comprobar que la orden sigue pendiente: si otra cosa (la CLI, otro worker) ya la hizo,
sale OBSOLETO y la cola la deja CANCELLED.

Las huellas no incluyen el estado de los documentos: un PDF que falla sigue con la misma huella y no genera órdenes
nuevas en cada vuelta (agota sus intentos y queda en DEAD_LETTER). Volver a subirlo (otro ``uploaded_at``) sí.
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

from vellum.core.almacen import Almacen

from .cola import Trabajo, job_id_de

PENDIENTES_PRE = ["UPLOADED", "MEASURED", "FAILED"]


@dataclass
class Config:
    """Lo que el worker pasa a las etapas."""

    ocr: str = "tesseract"               # motor de OCR de la fase 01: tesseract · auto · azure · none
    procesos: int = 2                    # procesos del preprocesado
    recortes: bool = True                # recortes a 300 ppp en el bucket pages
    ifc_schema: str = "IFC4"
    engine_version: str | None = None    # versión del motor IFC (se calcula al arrancar)


@dataclass
class Salida:
    """Cómo acabó una orden."""

    estado: str                          # HECHO · OBSOLETO · FALLO
    resultado: dict[str, Any] = field(default_factory=dict)
    tipo: str | None = None
    detalle: str | None = None
    reintentable: bool = True

    @classmethod
    def hecho(cls, **resultado: Any) -> "Salida":
        return cls("HECHO", resultado)

    @classmethod
    def obsoleto(cls, motivo: str) -> "Salida":
        return cls("OBSOLETO", {"motivo": motivo})

    @classmethod
    def fallo(cls, tipo: str, detalle: str, *, reintentable: bool = True, **resultado: Any) -> "Salida":
        return cls("FALLO", resultado, tipo, detalle, reintentable)


def huella(*partes: Any) -> str:
    return hashlib.sha256(json.dumps(partes, sort_keys=True, default=str).encode()).hexdigest()


def _rev(v: Any) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def _clave(tag: str | None, alternativa: str) -> str:
    return (tag or alternativa).strip().upper()


@dataclass
class Etapa:
    nombre: str
    planificar: Callable[[Almacen, Config], list[Trabajo]]
    ejecutar: Callable[[Almacen, Trabajo, Config], Salida]


# ------------------------------------------------------------------------------------------------- fase 01

def _fase01():
    from vellum.fase01_ingesta import cli as f01
    return f01


def _docs_pendientes_pre(db: Almacen, tag: str | None = None) -> list[dict]:
    igual = {"file_ext": "pdf", **({"tag": tag} if tag else {})}
    return [d for d in db.leer("documents", ["doc_id", "tag", "equipment_id", "content_sha256", "uploaded_at",
                                             "file_name", "ingest_status"], igual=igual, en={"ingest_status": PENDIENTES_PRE})
            if d.get("tag")]


def planificar_preprocess(db: Almacen, cfg: Config) -> list[Trabajo]:
    from vellum.fase01_ingesta.config import PREPROC_VERSION

    por_tag: dict[str, list[dict]] = defaultdict(list)
    for d in _docs_pendientes_pre(db):
        por_tag[d["tag"]].append(d)
    out = []
    for tag, docs in sorted(por_tag.items()):
        h = huella("PREPROCESS", tag, PREPROC_VERSION, sorted((d["doc_id"], d.get("content_sha256"),
                                                                str(d.get("uploaded_at"))) for d in docs))
        out.append(Trabajo(job_id=job_id_de("PREPROCESS", h), etapa="PREPROCESS", sujeto=tag, clave=_clave(tag, tag),
                           huella=h, tag=tag, equipment_id=docs[0].get("equipment_id"),
                           datos={"doc_ids": sorted(d["doc_id"] for d in docs), "preproc_version": PREPROC_VERSION}))
    return out


def ejecutar_preprocess(db: Almacen, t: Trabajo, cfg: Config) -> Salida:
    if not _docs_pendientes_pre(db, t.tag):
        return Salida.obsoleto("el equipo ya no tiene PDF por preprocesar")
    f01 = _fase01()
    args = f01.build_parser().parse_args(
        ["preprocess", "--tag", t.tag, "--ocr", cfg.ocr, "--workers", str(max(1, cfg.procesos))]
        + ([] if cfg.recortes else ["--no-tiles"]))
    rc = f01.cmd_preprocess(db, args)
    docs = db.leer("documents", ["file_name", "ingest_status", "ingest_error"], igual={"tag": t.tag, "file_ext": "pdf"})
    hechos = sum(1 for d in docs if d.get("ingest_status") == "PREPROCESSED")
    if rc == 0:
        return Salida.hecho(preprocesados=hechos)
    fallidos = [f"{d['file_name']}: {d.get('ingest_error') or ''}"[:500] for d in docs if d.get("ingest_status") == "FAILED"]
    tipo = "CONFIG" if rc == 2 else "PREPROCESS_FAILED"
    return Salida.fallo(tipo, "\n".join(fallidos) or f"preprocess salió con {rc}", preprocesados=hechos)


def _sin_clasificar(db: Almacen, tag: str | None = None) -> list[dict]:
    f01 = _fase01()
    docs = db.leer("documents", ["doc_id", "tag", "equipment_id", "doc_type", "ingest_status", "file_ext",
                                 "uploaded_at"], igual={"tag": tag} if tag else None)
    return [d for d in docs if f01.unclassified(d)]


def planificar_classify(db: Almacen, cfg: Config) -> list[Trabajo]:
    por_tag: dict[str, list[dict]] = defaultdict(list)
    for d in _sin_clasificar(db):
        por_tag[d["tag"]].append(d)
    out = []
    for tag, docs in sorted(por_tag.items()):
        h = huella("CLASSIFY", tag, sorted((d["doc_id"], str(d.get("uploaded_at"))) for d in docs))
        out.append(Trabajo(job_id=job_id_de("CLASSIFY", h), etapa="CLASSIFY", sujeto=tag, clave=_clave(tag, tag),
                           huella=h, tag=tag, equipment_id=docs[0].get("equipment_id"),
                           datos={"doc_ids": sorted(d["doc_id"] for d in docs)}))
    return out


def ejecutar_classify(db: Almacen, t: Trabajo, cfg: Config) -> Salida:
    if not _sin_clasificar(db, t.tag):
        return Salida.obsoleto("el equipo ya no tiene documentos sin clasificar")
    f01 = _fase01()
    rc = f01.cmd_classify(db, f01.build_parser().parse_args(["classify", "--tag", t.tag]))
    if rc != 0:
        return Salida.fallo("CLASSIFY_FAILED", f"classify salió con {rc}")
    eq = db.leer("equipment", ["classification_status", "profile_id", "equipment_class"], igual={"tag": t.tag})
    e = eq[0] if eq else {}
    res = {k: e.get(k) for k in ("classification_status", "profile_id", "equipment_class")}
    if e.get("classification_status") == "NEEDS_REVIEW" or not e.get("profile_id"):
        res["aviso"] = (f"necesita revisión humana: python -m vellum ingesta review --tag {t.tag}"
                        if e.get("classification_status") == "NEEDS_REVIEW" else
                        "sin perfil de procesado: la extracción espera a que lo tenga")
    return Salida.hecho(**res)


# ------------------------------------------------------------------------------------------------- fase 02

def planificar_extract(db: Almacen, cfg: Config) -> list[Trabajo]:
    from vellum.fase02_extraccion import extraccion as X
    from vellum.fase02_extraccion import ordenes as O

    out = []
    for j in X.pendientes(db, O.ordenes(db)):
        out.append(Trabajo(job_id=j["job_id"], etapa="EXTRACT", sujeto=f"{j['tag']} rev{j['rev']}",
                           clave=_clave(j["tag"], j["job_id"]), huella=j["input_fingerprint"], tag=j["tag"],
                           rev=str(j["rev"]), equipment_id=j.get("equipment_id"), orden=_rev(j["rev"]),
                           datos={k: j.get(k) for k in ("ga_doc_id", "hdm_doc_id", "vesor_doc_id", "estructura_doc_id",
                                                        "profile_id", "extractor_version", "job_type", "warnings")}))
    return out


def ejecutar_extract(db: Almacen, t: Trabajo, cfg: Config) -> Salida:
    from vellum.fase02_extraccion import extraccion as X
    from vellum.fase02_extraccion import ordenes as O
    from vellum.fase02_extraccion.determinista import DeterministicExtractor

    job = next((j for j in O.ordenes(db, tags=[t.tag]) if j["job_id"] == t.job_id), None)
    if job is None:
        return Salida.obsoleto("la orden ya no sale de documents y equipment (otro documento o versión del extractor)")
    if not X.pendientes(db, [job]):
        return Salida.obsoleto("la revisión ya tiene extracción vigente")
    r = X.run(db, [job], DeterministicExtractor())[0]
    if r["status"] == "EXTRACTED":
        return Salida.hecho(extraction_id=r["extraction_id"], lecturas=r["n_readings"], faltan=r["missing"][:30],
                            avisos=r.get("warnings") or [])
    return Salida.fallo(r.get("error_type") or "EXTRACTION_FAILED", r.get("error") or "")


# ------------------------------------------------------------------------------------------------- fase 03

def planificar_infer(db: Almacen, cfg: Config) -> list[Trabajo]:
    from vellum.fase03_inferencia import tablas as T

    return [Trabajo(job_id=job_id_de("INFER", ex["extraction_id"]), etapa="INFER", sujeto=ex["extraction_id"],
                    clave=_clave(ex.get("tag"), ex["extraction_id"]), huella=ex["extraction_id"], tag=ex.get("tag"),
                    rev=str(ex.get("rev")), equipment_id=ex.get("equipment_id"), orden=_rev(ex.get("rev")),
                    datos={"extraction_id": ex["extraction_id"]})
            for ex in T.pendientes(db)]


def ejecutar_infer(db: Almacen, t: Trabajo, cfg: Config) -> Salida:
    from vellum.fase03_inferencia import tablas as T

    ex_id = t.datos.get("extraction_id") or t.sujeto
    if ex_id not in {e["extraction_id"] for e in T.pendientes(db, tags=[t.tag] if t.tag else None)}:
        return Salida.obsoleto("la extracción ya tiene JSON definitivo o dejó de ser la vigente")
    res, v, _ = T.run_extraction(db, ex_id, judge=None, write=True)
    return Salida.hecho(validated_extraction_id=v.get("validated_extraction_id"), review_status=res.review_status,
                        preguntas=len(res.questions), campos=v.get("n_fields"), no_cumple=res.errors[:10])


# ------------------------------------------------------------------------------------------------- fases 04–06

def _referencia(db: Almacen, equipment_id: str | None) -> str | None:
    """Clave del IFC de referencia que el equipo tiene ahora: entra en el job_id para que una referencia nueva dé una
    orden nueva (el tramo IFC vuelve a validar contra ella)."""
    if not equipment_id:
        return None
    from vellum.fase05_validacion_ifc.g11_referencia import documento_referencia

    try:
        return (documento_referencia(db, equipment_id=equipment_id) or {}).get("storage_path")
    except Exception:  # noqa: BLE001 — sin referencia legible, la orden es la de siempre
        return None


def planificar_ifc(db: Almacen, cfg: Config) -> list[Trabajo]:
    from vellum.core.orquestador.ifc.ordenes import pendientes

    out = []
    for o in pendientes(db, engine_version=cfg.engine_version, ifc_schema=cfg.ifc_schema):
        ref = _referencia(db, o.get("equipment_id"))
        out.append(Trabajo(job_id=job_id_de("IFC", f"{o['ifc_job_id']}|{ref or ''}"), etapa="IFC", sujeto=o["json_id"],
                           clave=_clave(o.get("tag"), o["json_id"]), huella=o["input_fingerprint"], tag=o.get("tag"),
                           rev=None if o.get("rev") is None else str(o.get("rev")), equipment_id=o.get("equipment_id"),
                           orden=_rev(o.get("rev")),
                           datos={k: o.get(k) for k in ("ifc_job_id", "source_table", "json_id", "json_sha256",
                                                        "engine_version", "ifc_schema")} | {"referencia": ref}))
    return out


def ejecutar_ifc(db: Almacen, t: Trabajo, cfg: Config) -> Salida:
    from vellum.core.orquestador.ifc.ciclo import refrescar_publicacion
    from vellum.core.orquestador.ifc.ordenes import pendientes
    from vellum.core.orquestador.ifc.proceso import procesar
    from vellum.fase04_motor_ifc import campos

    orden = next((o for o in pendientes(db, engine_version=cfg.engine_version, ifc_schema=cfg.ifc_schema,
                                        tags=[t.tag] if t.tag else None)
                  if o["ifc_job_id"] == t.datos.get("ifc_job_id")), None)
    if orden is None:
        return Salida.obsoleto("la versión ya tiene IFC validado de este motor (o dejó de compilarse)")
    campos.rellenar(db)                  # extracted_fields de las versiones que no lo tengan (las MODIFIED)
    r = procesar(db, orden)
    if r.status != "SUCCEEDED":
        return Salida.fallo(r.error_type or "IFC_INVALID", r.detail or "", reintentable=r.retryable)
    eq, rev = orden.get("equipment_id"), str(orden.get("rev"))
    pub = refrescar_publicacion(db, [(eq, rev)]) if eq and rev not in ("None", "") else []
    return Salida.hecho(artifact_id=r.artifact_id, artifact_status=r.artifact_status, diff_id=r.diff_id,
                        publicado=bool(pub and pub[0].get("publicado")))


ETAPAS_POR_DEFECTO: dict[str, Etapa] = {
    "PREPROCESS": Etapa("PREPROCESS", planificar_preprocess, ejecutar_preprocess),
    "CLASSIFY": Etapa("CLASSIFY", planificar_classify, ejecutar_classify),
    "EXTRACT": Etapa("EXTRACT", planificar_extract, ejecutar_extract),
    "INFER": Etapa("INFER", planificar_infer, ejecutar_infer),
    "IFC": Etapa("IFC", planificar_ifc, ejecutar_ifc),
}

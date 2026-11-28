"""Órdenes de extracción: qué documentos lee el extractor para cada equipo y revisión de su GA.

Una orden tiene la misma forma que una fila de ``ops.extraction_jobs`` de hack-tc03 (``job_id``, ``ga_doc_id``,
``hdm_doc_id``, ``vesor_doc_id``, ``estructura_doc_id``, ``preproc_version``, ``extractor_version``…), pero aquí se
calcula al vuelo desde ``documents`` y ``equipment``: la cola y el orquestador llegan al final, y entonces guardarán
estas mismas órdenes. El ``job_id`` es determinista (uuid5 de la huella de entradas y versiones), así que la misma
orden da siempre la misma extracción, y cambiar de documento, de perfil o de versión del extractor da una nueva.

* Una orden por (equipo, revisión del GA). HDM de la misma revisión si existe; si no, el vigente. VESOR y ESTRUCTURA
  vigentes. ``input_fingerprint`` con documentos, versiones, perfil y versión de etiquetas.
* Solo equipos clasificados (con ``profile_id``): sin perfil no se sabe qué campos son obligatorios.

Viene de hack-tc03: ``build_jobs`` de ``extract/local_jobs.py``. ``build_equipment`` (el sustituto de la clasificación)
y ``extract/profiles.py`` no hacen falta: ``equipment`` lo rellena la fase 01 y los perfiles están en
``processing_profiles``.
"""

from __future__ import annotations

import hashlib
import json
import uuid

from vellum.core.almacen import Almacen

from .determinista.vocabulario import VERSION as EXTRACTOR_VERSION      # reglas + vocabulario: entra en la huella

SCHEMA_VERSION = "ga2model.readings/1.0"
PREPROC_VERSION = "v1"          # la de la fase 01 (fase01_ingesta.config.PREPROC_VERSION): las páginas que se leen
ROLE = {"GA": "GA", "DATASHEET": "HDM", "ORIENTATION": "VESOR", "STRUCTURE": "ESTRUCTURA"}


def _fingerprint(parts: dict) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


def build_jobs(documents: list[dict], equipment: list[dict], profiles: dict[str, dict],
               preproc_version: str = PREPROC_VERSION, tags: list[str] | None = None) -> list[dict]:
    """Órdenes para los equipos dados (con sus documentos y los perfiles de ``processing_profiles`` por id)."""
    pdfs = [d for d in documents if d.get("file_ext") == "pdf" and d.get("ingest_status") != "DUPLICATE"]
    jobs = []
    for eq in sorted(equipment, key=lambda e: e["tag"]):
        if tags and eq["tag"] not in tags:
            continue
        if not eq.get("profile_id") or eq["profile_id"] not in profiles:
            continue
        docs = [d for d in pdfs if d.get("equipment_id") == eq["equipment_id"]]
        role = lambda r: [d for d in docs if ROLE.get((d.get("doc_type") or d.get("doc_type_hint") or "").upper()) == r]  # noqa: E731
        gas = sorted(role("GA"), key=lambda d: d.get("rev") or 0)
        prof = profiles[eq["profile_id"]]

        def pick(r: str, rev):
            cands = role(r)
            same = [d for d in cands if rev is not None and d.get("rev") == rev]
            if same:
                return same[0]["doc_id"]
            latest = [d for d in cands if d.get("is_latest")] or cands
            return latest[0]["doc_id"] if latest else None

        prev = None
        for i, ga in enumerate(gas):
            hdm, vesor, est = pick("HDM", ga.get("rev")), pick("VESOR", None), pick("ESTRUCTURA", None)
            warnings = (["sin HDM"] if not hdm else []) + (["sin VESOR"] if not vesor else []) + \
                       (["perfil sin supported_layouts: el determinista se aplica igual (alcance vessels)"]
                        if not prof.get("supported_layouts") else [])
            fp = _fingerprint({"ga": ga["doc_id"], "hdm": hdm, "vesor": vesor, "est": est, "profile": eq["profile_id"],
                               "label_version": eq.get("label_version"), "kind": "DETERMINISTIC",
                               "version": EXTRACTOR_VERSION, "schema": SCHEMA_VERSION, "preproc": preproc_version})
            job_id = str(uuid.uuid5(uuid.NAMESPACE_URL, fp))
            jobs.append({
                "job_id": job_id, "equipment_id": eq["equipment_id"], "tag": eq["tag"], "rev": ga.get("rev"),
                "job_type": "INITIAL" if i == 0 else "REVISION", "profile_id": eq["profile_id"],
                "label_version": eq.get("label_version"), "extractor_kind": "DETERMINISTIC", "ga_doc_id": ga["doc_id"],
                "ga_status": ga.get("ingest_status"), "hdm_doc_id": hdm, "vesor_doc_id": vesor,
                "estructura_doc_id": est, "base_job_id": prev, "preproc_version": preproc_version,
                "extractor_version": EXTRACTOR_VERSION, "schema_version": SCHEMA_VERSION, "input_fingerprint": fp,
                "warnings": warnings})
            prev = job_id
    return jobs


def profiles(db: Almacen) -> dict[str, dict]:
    """Perfiles activos de ``processing_profiles`` por id."""
    return {p["profile_id"]: p for p in db.leer("processing_profiles") if p.get("active") is not False}


def ordenes(db: Almacen, tags: list[str] | None = None, preproc_version: str = PREPROC_VERSION) -> list[dict]:
    """Todas las órdenes que salen hoy de ``documents`` y ``equipment`` (de los TAG dados, o de todos)."""
    eq = db.leer("equipment", **({"en": {"tag": tags}} if tags else {}))
    docs = db.leer("documents", en={"equipment_id": [e["equipment_id"] for e in eq]}, orden=["doc_id"])
    return build_jobs(docs, eq, profiles(db), preproc_version=preproc_version, tags=tags)


def sin_perfil(db: Almacen, tags: list[str] | None = None) -> list[dict]:
    """Equipos que no tienen orden porque aún no tienen perfil (sin clasificar o perfil inactivo)."""
    activos = profiles(db)
    eq = db.leer("equipment", **({"en": {"tag": tags}} if tags else {}))
    return [e for e in eq if not e.get("profile_id") or e["profile_id"] not in activos]

"""Órdenes del motor IFC: una por versión del JSON (``validated_extractions`` o ``modified_extractions``), versión del
motor y esquema IFC.

Cada versión del JSON tiene **su** orden, que fija la tabla, el id y el ``json_sha256``: el motor compila exactamente
esa versión aunque mientras tanto aparezcan otras, y si el JSON leído ya no es el de la orden no compila nada
(``HASH_MISMATCH``). Dos cambios sobre la misma base son dos versiones, dos órdenes y dos IFC; nada se pisa.

Aquí las órdenes se calculan al vuelo, sin cola: una versión está **pendiente** si no tiene un artefacto validado
(``ifc_artifacts`` con ``schema_valid`` no nulo) de esta versión del motor y este esquema, comparado (G11) con la
referencia que el equipo tiene ahora. Una orden tiene la forma de
una fila de ``ops.ifc_jobs`` de hack-tc03 y su ``ifc_job_id`` sale de la misma huella, así que cuando llegue la cola
(migración ``ops``, con reservas, reintentos y DEAD_LETTER) guardará estas mismas órdenes.

Orden de proceso (el de ``READY_SQL``): agrupadas por equipo y, dentro de cada uno, de la revisión más baja a la más
alta, porque la rev2 necesita la rev1 ya compilada para el delta (``revision_anterior``).

Viene de hack-tc03: ``ga2model/ifc_jobs.py`` (huella y forma de la orden) y ``MISSING_VERSIONS_SQL``, ``READY_SQL`` y
``PREVIOUS_SQL`` / ``previous_revision`` de ``ga2model/ifc/queue_worker.py``.
"""
from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from vellum.core.almacen import Almacen
from vellum.core.contrato import esquema as S
from vellum.fase04_motor_ifc.entrada import SOURCE_TABLES, JobError, leer_version
from vellum.fase05_validacion_ifc.g11_referencia import documento_referencia

FUENTES_EXCLUIDAS = ("SUPERSEDED", "REJECTED")   # un JSON original así no se compila (ni sus modificaciones)


def fingerprint(json_id: str, json_sha256: str, engine_version: str, ifc_schema: str,
                ifc_template: str | None) -> str:
    """Huella de la orden: misma versión, mismo motor, mismo esquema y misma plantilla → misma orden."""
    key = "|".join([json_id, json_sha256, engine_version, ifc_schema, ifc_template or ""])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def nueva_orden(version: Mapping[str, Any], *, engine_version: str, ifc_schema: str = "IFC4",
                ifc_template: str | None = None, requested_by: str = "motor-ifc", now: Any = None,
                priority: int = 0) -> dict[str, Any]:
    """Orden para una versión del JSON (``new_job`` de hack-tc03, sin los campos de reserva y reintento).

    ``version`` lleva ``source_table`` (VALIDATED o MODIFIED), ``validated_extraction_id``, ``modification_id`` (nulo
    en VALIDATED), ``json_sha256`` y, si se conocen, ``equipment_id``, ``tag``, ``rev`` y ``profile_id``."""
    source = version["source_table"]
    if source not in SOURCE_TABLES:
        raise ValueError(f"source_table desconocida: {source!r}")
    mod = version.get("modification_id")
    if (source == "MODIFIED") != bool(mod):
        raise ValueError("MODIFIED lleva modification_id y VALIDATED no")
    json_id = mod if source == "MODIFIED" else version["validated_extraction_id"]
    fp = fingerprint(json_id, version["json_sha256"], engine_version, ifc_schema, ifc_template)
    return {
        "ifc_job_id": f"ifcjob-{fp[:32]}", "source_table": source, "json_id": json_id,
        "validated_extraction_id": version["validated_extraction_id"], "modification_id": mod,
        "equipment_id": version.get("equipment_id"), "json_sha256": version["json_sha256"],
        "tag": version.get("tag"), "rev": version.get("rev"), "profile_id": version.get("profile_id"),
        "ifc_template": ifc_template, "engine_version": engine_version, "ifc_schema": ifc_schema,
        "input_fingerprint": fp, "status": "PENDING", "priority": priority, "requested_by": requested_by,
        "created_at": now, "written_at": version.get("written_at"),
    }


def _texto(v: Any) -> str:
    return "" if v is None else (v.isoformat() if hasattr(v, "isoformat") else str(v))


def _rev(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("inf")


def versiones(db: Almacen) -> list[dict[str, Any]]:
    """Las versiones del JSON que el motor puede compilar: las validadas que no están SUPERSEDED ni REJECTED y las
    modificadas cuyo JSON original tampoco lo está (``MISSING_VERSIONS_SQL`` sin el cruce con la cola)."""
    validas = db.leer("validated_extractions",
                      ["validated_extraction_id", "equipment_id", "tag", "rev", "profile_id", "json_sha256", "status",
                       "created_at"])
    por_id = {v["validated_extraction_id"]: v for v in validas}
    out = [
        {"source_table": "VALIDATED", "validated_extraction_id": v["validated_extraction_id"],
         "modification_id": None, "json_id": v["validated_extraction_id"], "json_sha256": v.get("json_sha256"),
         "equipment_id": v.get("equipment_id"), "tag": v.get("tag"), "rev": v.get("rev"),
         "profile_id": v.get("profile_id"), "written_at": v.get("created_at")}
        for v in validas if (v.get("status") or "VALIDATED") not in FUENTES_EXCLUIDAS
    ]
    for m in db.leer("modified_extractions",
                     ["modification_id", "validated_extraction_id", "equipment_id", "tag", "rev", "json_sha256",
                      "modified_at"]):
        v = por_id.get(m["validated_extraction_id"])
        if v is None or (v.get("status") or "VALIDATED") in FUENTES_EXCLUIDAS:
            continue
        out.append({"source_table": "MODIFIED", "validated_extraction_id": m["validated_extraction_id"],
                    "modification_id": m["modification_id"], "json_id": m["modification_id"],
                    "json_sha256": m.get("json_sha256"), "equipment_id": m.get("equipment_id") or v.get("equipment_id"),
                    "tag": m.get("tag"), "rev": m.get("rev"), "profile_id": v.get("profile_id"),
                    "written_at": m.get("modified_at")})
    out.sort(key=lambda x: (_texto(x["written_at"]), x["json_id"]))
    return out


def compiladas(db: Almacen, *, engine_version: str, ifc_schema: str = "IFC4") -> set[str]:
    """``json_id`` con un artefacto ya validado por este motor y en este esquema (los que no están pendientes).

    Validado contra la referencia **actual** del equipo: si el G11 se hizo sin referencia y ahora la hay, o con otra
    (la clave en ``documents`` cambió), la versión vuelve a estar pendiente para que G11 la compare con la nueva."""
    arts = [a for a in db.leer("ifc_artifacts", ["artifact_id", "snapshot_id", "equipment_id", "schema_valid"],
                                igual={"compiler_version": engine_version, "ifc_schema": ifc_schema})
            if a.get("schema_valid") is not None]
    if not arts:
        return set()
    usada = {r["artifact_id"]: r.get("reference_uri") for r in db.leer(
        "reference_comparisons", ["artifact_id", "reference_uri"], en={"artifact_id": [a["artifact_id"] for a in arts]})}
    actual = {eq: (documento_referencia(db, equipment_id=eq) or {}).get("storage_path")
              for eq in {a.get("equipment_id") for a in arts} if eq}
    return {a["snapshot_id"] for a in arts
            if not a.get("equipment_id") or usada.get(a["artifact_id"]) == actual.get(a["equipment_id"])}


def ordenar(ordenes: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Por equipo (el que tiene la orden más antigua primero) y, dentro de cada uno, de la revisión más baja a la más
    alta; a igual revisión, por fecha de escritura e id (``READY_SQL`` sin prioridades)."""
    ordenes = list(ordenes)
    primero: dict[Any, str] = {}
    for o in ordenes:
        t = _texto(o.get("written_at"))
        primero[o.get("tag")] = min(primero.get(o.get("tag"), t), t)
    return sorted(ordenes, key=lambda o: (primero[o.get("tag")], _texto(o.get("tag")), _rev(o.get("rev")),
                                          _texto(o.get("written_at")), o["json_id"]))


def pendientes(db: Almacen, *, engine_version: str, ifc_schema: str = "IFC4", tags: Iterable[str] | None = None,
               json_id: str | None = None, todas: bool = False, now: Any = None) -> list[dict[str, Any]]:
    """Las órdenes por compilar, en orden de proceso. ``todas`` incluye las ya compiladas por este motor (recompila);
    ``json_id`` se queda con la orden de esa versión."""
    hechas = set() if todas else compiladas(db, engine_version=engine_version, ifc_schema=ifc_schema)
    tags = set(tags) if tags else None
    out = [nueva_orden(v, engine_version=engine_version, ifc_schema=ifc_schema, now=now)
           for v in versiones(db)
           if v["json_id"] not in hechas and (tags is None or v.get("tag") in tags)
           and (json_id is None or v["json_id"] == json_id)]
    return ordenar(out)


@dataclass
class RevisionAnterior:
    """La revisión anterior ya compilada de un equipo: su modelo y su artefacto (para el delta y el IFC↔IFC)."""

    model: S.EquipmentModel
    artifact_id: str
    uri: str | None
    json_id: str


def revision_anterior(db: Almacen, orden: Mapping[str, Any]) -> RevisionAnterior | None:
    """La última compilación de la revisión más alta por debajo de la de la orden, del mismo TAG y esquema.

    Cuenta cualquier compilación terminada (validada, con ``schema_valid`` no nulo), sea cual sea su estado o su
    motor, como las órdenes SUCCEEDED de hack-tc03. Sin anterior, o si su JSON ya no se puede leer: ``None``."""
    tag, rev = orden.get("tag"), orden.get("rev")
    if tag is None or rev is None:
        return None
    arts = [a for a in db.leer("ifc_artifacts",
                               ["artifact_id", "snapshot_id", "extraction_id", "rev", "uri", "schema_valid",
                                "created_at"],
                               igual={"tag": tag, "ifc_schema": orden.get("ifc_schema") or "IFC4"})
            if a.get("schema_valid") is not None and _rev(a.get("rev")) < _rev(rev)]
    if not arts:
        return None
    arts.sort(key=lambda a: (_rev(a.get("rev")), _texto(a.get("created_at")), a["artifact_id"]), reverse=True)
    prev = arts[0]
    # compilar_version deja snapshot_id = json_id y extraction_id = el JSON original: si coinciden, es VALIDATED
    source = "VALIDATED" if prev["snapshot_id"] == prev.get("extraction_id") else "MODIFIED"
    try:
        ver = leer_version(db, source, prev["snapshot_id"])
    except JobError:
        return None
    return RevisionAnterior(model=ver.model, artifact_id=prev["artifact_id"], uri=prev.get("uri"),
                            json_id=prev["snapshot_id"])

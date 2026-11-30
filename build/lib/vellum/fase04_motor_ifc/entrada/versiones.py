"""Lectura de una versión del JSON definitivo desde el almacén, solo si es exactamente la que se pide.

El motor absorbe de dos tablas:

* ``validated_extractions``: la versión 0, la de la inferencia (``source_table = VALIDATED``).
* ``modified_extractions``: cada versión que guarda un ingeniero (``source_table = MODIFIED``).

Se pide una versión por su tabla y su id (``json_id``) y, si se conoce, su ``json_sha256``. Se comprueba el hash
guardado en la fila y, en la capa B, el recalculado sobre el payload (``capas.model_sha256``): si algo no cuadra,
``JobError`` y no se compila.

Viene de hack-tc03: ``checked_payload`` y ``JobError`` de ``ga2model/ifc_jobs.py``, y ``_as_dict``,
``contract_hash_fn`` y ``load_job_model`` de ``ga2model/ifc/queue_worker.py``, sin la cola (``ops.ifc_jobs``), que
llega con el orquestador. Los ``error_type`` son los de entonces (NOT_FOUND, HASH_MISMATCH, INVALID_JSON).
"""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from vellum.core.almacen import Almacen
from vellum.core.contrato import capas
from vellum.core.contrato import esquema as S

from .carga import load_equipment_payload

SOURCE_TABLES: dict[str, tuple[str, str]] = {
    "VALIDATED": ("validated_extractions", "validated_extraction_id"),
    "MODIFIED": ("modified_extractions", "modification_id"),
}

RETRYABLE_ERRORS = ("TRANSIENT",)  # el motor es determinista: repetir otro error daría el mismo resultado


class JobError(Exception):
    """Fallo al preparar o compilar una versión, con su ``error_type``."""

    def __init__(self, error_type: str, detail: str):
        super().__init__(f"{error_type}: {detail}")
        self.error_type = error_type
        self.detail = detail

    @property
    def retryable(self) -> bool:
        return self.error_type in RETRYABLE_ERRORS


def _as_dict(payload: Any) -> dict:
    """El payload tal como lo devuelve el almacén: dict (jsonb) o texto JSON."""
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError as exc:
            raise JobError("INVALID_JSON", str(exc)) from exc
    if not isinstance(payload, dict):
        raise JobError("INVALID_JSON", f"payload de tipo {type(payload).__name__}")
    return payload


def contract_hash_fn(payload: dict) -> Callable[[dict], str] | None:
    """Recalcula el hash solo donde el contrato lo fija: capa B con ``model_sha256``.

    Para ``EquipmentModel`` 1.x no hay un hash común entre productores y se compara solo el guardado en la fila.
    """
    if payload.get("schema") != capas.MODEL_VERSION:
        return None
    return capas.model_sha256


def checked_payload(job: Mapping[str, Any], row: Mapping[str, Any] | None,
                    hash_fn: Callable[[dict], str] | None = None) -> dict:
    """El JSON de la fila leída, solo si es exactamente el pedido.

    ``job`` lleva ``source_table``, ``json_id`` y ``json_sha256`` (el esperado). Comprueba el ``json_sha256`` guardado
    en la fila y, con ``hash_fn`` (por ejemplo ``capas.model_sha256``), el hash recalculado sobre el payload. Si algo
    no cuadra, ``JobError`` y no se compila.
    """
    if row is None:
        raise JobError("NOT_FOUND", f"{job['source_table']} {job['json_id']} no existe")
    if row["json_sha256"] != job["json_sha256"]:
        raise JobError("HASH_MISMATCH", f"la fila tiene {row['json_sha256']} y la orden {job['json_sha256']}")
    payload = row["payload"]
    if isinstance(payload, (str, bytes)):
        try:
            payload = json.loads(payload)
        except ValueError as exc:
            raise JobError("INVALID_JSON", str(exc)) from exc
    if hash_fn is not None and hash_fn(payload) != job["json_sha256"]:
        raise JobError("HASH_MISMATCH", "el payload no corresponde a su json_sha256")
    return payload


@dataclass
class Version:
    """Una versión del JSON definitivo lista para compilar."""

    source_table: str               # VALIDATED · MODIFIED
    json_id: str                    # validated_extraction_id o modification_id
    validated_extraction_id: str    # el JSON original de la inferencia
    modification_id: str | None
    equipment_id: str | None
    tag: str | None
    rev: int | None
    profile_id: str | None
    json_sha256: str
    model: S.EquipmentModel
    template: str | None            # plantilla IFC que declara el propio JSON


def leer_version(db: Almacen, source_table: str, json_id: str, json_sha256: str | None = None) -> Version:
    """Lee la versión ``json_id`` de su tabla, comprueba su hash y la carga como modelo.

    Sin ``json_sha256`` se toma el guardado en la fila como esperado (y se sigue comprobando el recalculado en la
    capa B). ``equipment_id`` y ``profile_id`` de una versión MODIFIED salen, si faltan, de su JSON original."""
    if source_table not in SOURCE_TABLES:
        raise ValueError(f"source_table desconocida: {source_table!r}")
    tabla, clave = SOURCE_TABLES[source_table]
    filas = db.leer(tabla, igual={clave: json_id})
    if not filas:
        raise JobError("NOT_FOUND", f"{source_table} {json_id} no existe")
    fila = filas[0]
    payload = _as_dict(fila["payload"])
    esperado = json_sha256 or fila.get("json_sha256")
    job = {"source_table": source_table, "json_id": json_id, "json_sha256": esperado}
    checked = checked_payload(job, {"payload": payload, "json_sha256": fila.get("json_sha256")},
                              hash_fn=contract_hash_fn(payload))
    try:
        model, template = load_equipment_payload(checked)
    except Exception as exc:  # validación del modelo o conversión desde capa B
        raise JobError("INVALID_JSON", f"{type(exc).__name__}: {exc}"[:2000]) from exc

    original = fila
    if source_table == "MODIFIED":
        orig = db.leer("validated_extractions", igual={"validated_extraction_id": fila["validated_extraction_id"]})
        original = orig[0] if orig else {}
    return Version(
        source_table=source_table,
        json_id=json_id,
        validated_extraction_id=str(fila["validated_extraction_id"]),
        modification_id=fila.get("modification_id"),
        equipment_id=fila.get("equipment_id") or original.get("equipment_id"),
        tag=fila.get("tag"),
        rev=fila.get("rev"),
        profile_id=original.get("profile_id"),
        json_sha256=str(esperado),
        model=model,
        template=template,
    )


def leer_metadatos(db: Almacen, *, equipment_id: str | None, tag: str | None,
                   profile_id: str | None) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Fila de ``equipment`` (por ``equipment_id`` o, si no se sabe, por TAG) y fila de ``processing_profiles`` (el
    perfil de la versión o, si no lo trae, el del equipo). ``None`` en lo que no exista."""
    eq_meta: dict[str, Any] | None = None
    if equipment_id:
        filas = db.leer("equipment", igual={"equipment_id": equipment_id})
    elif tag:
        filas = db.leer("equipment", igual={"tag": tag}, orden=["equipment_id"])
    else:
        filas = []
    if filas:
        eq_meta = filas[0]
    pid = profile_id or (eq_meta.get("profile_id") if eq_meta else None)
    prof_meta: dict[str, Any] | None = None
    if pid:
        filas = db.leer("processing_profiles", igual={"profile_id": str(pid)})
        prof_meta = filas[0] if filas else None
    return eq_meta, prof_meta

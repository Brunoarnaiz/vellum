"""El IFC de referencia de un equipo: el documento ``REFERENCE_MODEL`` más reciente de ``documents``.

Se busca por ``equipment_id`` (o por TAG si no se sabe) y gana el vigente (``is_latest``), luego la revisión más alta,
la subida más reciente y el ``doc_id``. El fichero está en el bucket ``documents`` con la clave de ``storage_path``.

Viene de hack-tc03: ``_auto_reference`` del notebook ``11_12_ifc_pipeline.py`` (allí, ``bronze.documents`` y un Volume
de Databricks como reserva; aquí solo ``documents`` y Storage).
"""
from __future__ import annotations

from vellum.core.almacen import Almacen

COLUMNAS = ["doc_id", "storage_path", "is_latest", "rev", "uploaded_at"]


def documento_referencia(db: Almacen, *, equipment_id: str | None = None, tag: str | None = None) -> dict | None:
    """Fila de ``documents`` del IFC de referencia del equipo, o ``None`` si no tiene."""
    if not equipment_id and not tag:
        return None
    filtro = {"doc_type": "REFERENCE_MODEL", **({"equipment_id": equipment_id} if equipment_id else {"tag": tag})}
    filas = db.leer("documents", COLUMNAS, igual=filtro)
    if not filas:
        return None
    filas.sort(key=lambda d: (bool(d.get("is_latest")), d.get("rev") if d.get("rev") is not None else -1,
                              str(d.get("uploaded_at") or ""), str(d["doc_id"])), reverse=True)
    return filas[0]


def buscar_referencia(db: Almacen, *, equipment_id: str | None = None, tag: str | None = None) -> tuple[str, str] | None:
    """(ruta local, clave en el bucket ``documents``) del IFC de referencia, bajado si hace falta; ``None`` si no hay.

    Una referencia registrada sin ``storage_path`` es un error de datos y no se calla."""
    doc = documento_referencia(db, equipment_id=equipment_id, tag=tag)
    if doc is None:
        return None
    clave = doc.get("storage_path")
    if not clave:
        raise ValueError(f"El IFC de referencia {doc['doc_id']} de {equipment_id or tag} está registrado sin storage_path")
    return str(db.bajar("documents", clave)), clave

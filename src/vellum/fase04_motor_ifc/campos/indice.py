"""Cada versión del JSON definitivo tiene su fila desglosada en ``extracted_fields`` (lo que consultan Datum, el visor,
el dashboard y el delta).

La fase 03 escribe la fila de su versión (VALIDATED) en la misma transacción que ``validated_extractions``, con los
veredictos del juez y las preguntas, que solo existen en ese momento. Quien guarda una versión MODIFIED (el «Aplicar»
de Datum, una respuesta a una pregunta o un relleno a mano) solo escribe ``modified_extractions``: sin este paso,
Datum seguiría contestando con el valor de antes de la modificación. Este paso cubre a todos y es idempotente: solo
inserta las versiones sin fila (por ``json_id``) y nunca toca las que ya están.

La fila sale de ``vellum.core.contrato.capas.desglose.extracted_fields_row`` (la misma función que la fase 03) con las
lecturas del extractor de esa versión (las fuentes de cada campo, de ``extractions.payload``) y la fecha del propio
JSON, para que «la versión vigente» (la más reciente por TAG y revisión) siga el orden real. Sin veredictos del juez ni
ids de pregunta; los campos cambiados por el ingeniero siguen saliendo como ENGINEER.

Viene de hack-tc03: ``rag/indice.py`` (allí iba por el SQL warehouse de Databricks; aquí, por el almacén).
"""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from vellum.core.almacen import Almacen
from vellum.core.contrato.capas.desglose import extracted_fields_row

EXCLUIDOS = ("SUPERSEDED", "REJECTED")      # JSON originales que ya no cuentan, ni ellos ni sus modificaciones


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, (str, bytes, bytearray)) else v


def _iso(ts: Any) -> Any:
    if ts is None or isinstance(ts, str):
        return ts.replace(" ", "T", 1) if isinstance(ts, str) else ts
    return ts.isoformat()


def pendientes(db: Almacen, limite: int | None = None) -> list[dict[str, Any]]:
    """Versiones (validadas vigentes y sus modificaciones) sin fila en ``extracted_fields``, de la más antigua a la
    más reciente. Cada una: ``source_table``, ``json_id``, ``validated_extraction_id``, ``modification_id``,
    ``equipment_id``, ``written_at`` y ``extraction_id`` (el JSON crudo de donde salen sus lecturas)."""
    hechas = {f["json_id"] for f in db.leer("extracted_fields", ["json_id"])}
    validas = {v["validated_extraction_id"]: v for v in db.leer(
        "validated_extractions", ["validated_extraction_id", "extraction_id", "equipment_id", "status", "created_at"])
        if (v.get("status") or "VALIDATED") not in EXCLUIDOS}
    out = [{"source_table": "VALIDATED", "json_id": vid, "validated_extraction_id": vid, "modification_id": None,
            "equipment_id": v.get("equipment_id"), "written_at": v.get("created_at"),
            "extraction_id": v.get("extraction_id")}
           for vid, v in validas.items() if vid not in hechas]
    for m in db.leer("modified_extractions",
                     ["modification_id", "validated_extraction_id", "equipment_id", "modified_at"]):
        v = validas.get(m["validated_extraction_id"])
        if v is None or m["modification_id"] in hechas:
            continue
        out.append({"source_table": "MODIFIED", "json_id": m["modification_id"],
                    "validated_extraction_id": m["validated_extraction_id"], "modification_id": m["modification_id"],
                    "equipment_id": m.get("equipment_id") or v.get("equipment_id"), "written_at": m.get("modified_at"),
                    "extraction_id": v.get("extraction_id")})
    out.sort(key=lambda p: (str(_iso(p["written_at"]) or ""), p["json_id"]))
    return out[:limite] if limite else out


def fila(db: Almacen, pendiente: dict[str, Any]) -> dict[str, Any]:
    """La fila de ``extracted_fields`` de una versión pendiente (salida de ``pendientes``)."""
    tabla, clave = (("validated_extractions", "validated_extraction_id") if pendiente["source_table"] == "VALIDATED"
                    else ("modified_extractions", "modification_id"))
    payload = _json(db.leer(tabla, ["payload"], igual={clave: pendiente["json_id"]})[0]["payload"])
    readings = None
    if pendiente.get("extraction_id"):
        ext = db.leer("extractions", ["payload"], igual={"extraction_id": pendiente["extraction_id"]})
        readings = _json(ext[0]["payload"]) if ext and ext[0].get("payload") else None
    return extracted_fields_row(
        payload, readings, json_id=pendiente["json_id"], source_table=pendiente["source_table"],
        validated_extraction_id=pendiente["validated_extraction_id"], equipment_id=pendiente.get("equipment_id"),
        created_at=_iso(pendiente.get("written_at")), modification_id=pendiente.get("modification_id"))


def rellenar(db: Almacen, *, dry_run: bool = False, limite: int | None = None,
             log: Callable[[str], None] = print) -> dict[str, Any]:
    """Inserta las filas que faltan. Devuelve un resumen; un JSON que no se pueda desglosar no para a los demás."""
    pend = pendientes(db, limite)
    hechos, errores = [], []
    for p in pend:
        try:
            row = fila(db, p)
            if not dry_run:
                db.guardar("extracted_fields", [row], "json_id")      # sin actualizar: nunca toca las que ya están
            hechos.append(f"{row['source_table']} {row['tag']} rev{row['rev']} {row['json_id']} ({row['n_fields']} campos)")
        except Exception as exc:  # noqa: BLE001
            errores.append(f"{p['source_table']} {p['json_id']}: {type(exc).__name__}: {exc}"[:300])
    for h in hechos:
        log(("   (simulado) " if dry_run else "   ✓ ") + h)
    for e in errores:
        log("   ✗ " + e)
    log(f"extracted_fields: {len(hechos)} versiones {'por desglosar' if dry_run else 'desglosadas'}, "
        f"{len(errores)} con error, {len(pend)} pendientes al empezar.")
    return {"pendientes": len(pend), "desglosadas": 0 if dry_run else len(hechos), "errores": errores,
            "dry_run": dry_run}

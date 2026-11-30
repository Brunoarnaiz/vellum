"""Del JSON definitivo al ``EquipmentModel`` que modela el motor.

Acepta la capa B (``capas.MODEL_VERSION``, lo que guardan ``validated_extractions`` y ``modified_extractions``), que se
proyecta con ``capas.compat.to_equipment_model``, o un ``EquipmentModel`` 1.x tal cual.

Viene de hack-tc03: ``load_equipment_payload``, ``extraction_row_to_equipment_with_template`` y
``extraction_row_to_equipment`` de ``ga2model/ifc/tables.py``. No se migran ``silver_to_equipment`` (leía las tablas
Silver por atributo de GA2MODEL, que vellum no tiene) ni ``_canonical_v1_to_equipment`` (era la conversión de reserva
para cuando ``contract.compat`` no se podía importar; en vellum siempre está en ``core``).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from vellum.core.contrato import capas
from vellum.core.contrato import esquema as S
from vellum.core.contrato.capas.compat import to_equipment_model

_CANON_BASIS_METHOD = {
    "READ": S.Method.VECTOR_TEXT,
    "RECONCILED": S.Method.VECTOR_TEXT,
    "HUMAN": S.Method.MANUAL,
    "DERIVED": S.Method.COMPUTED,
    "STANDARD": S.Method.INFERRED,
    "INFERRED": S.Method.INFERRED,
    "DEFAULT": S.Method.INFERRED,
}

_CANON_UNIT = {"barg": "barg", "bara": "bara", "degC": "°C", "mm": "mm", "kg": "kg", "m3": "m3", "in": "in", "deg": "deg"}


def _canon_traced(cls: type[S.Traced], p: dict[str, Any] | None, unit: str | None = None, value: Any = None) -> Any:
    """Un parámetro de la capa B (``{"v", "u", "b", "conf", "ev", "rule"}``) como campo trazado del modelo."""
    if p is None:
        return cls()
    v = p.get("v") if value is None else value
    if v is None:
        return cls()
    b = str(p.get("b") or "INFERRED").upper()
    conf = max(0.0, min(1.0, float(p.get("conf", 0.7))))
    method = _CANON_BASIS_METHOD.get(b, S.Method.COMPUTED)
    status = S.Status.CORRECTED if b == "HUMAN" else S.Status.DRAFT
    ev = p.get("ev")
    src = None
    if isinstance(ev, dict) and ev.get("doc_id"):
        bbox = ev.get("bbox") or []
        boxes = [S.Box(x0=float(bbox[0]), y0=float(bbox[1]), x1=float(bbox[2]), y1=float(bbox[3]))] if len(bbox) == 4 else []
        src = S.Source(doc=str(ev["doc_id"]), page=ev.get("page"), boxes=boxes, text=ev.get("raw"))
    kw: dict[str, Any] = {"confidence": conf, "method": method, "status": status, "source": src}
    if p.get("rule"):
        kw["reason"] = str(p["rule"])
    if cls is S.Text:
        return cls(value=str(v), **kw)
    if cls is S.Integer:
        return cls(value=int(round(float(v))), **kw)
    if issubclass(cls, S.Quantity):
        u = unit or _CANON_UNIT.get(str(p.get("u") or ""), p.get("u"))
        return cls(value=float(v), unit=u, **kw)
    return cls(value=v, **kw)


def _canonical_to_equipment(data: dict[str, Any]) -> tuple[S.EquipmentModel, str | None]:
    """Capa B → ``EquipmentModel`` y la plantilla IFC que declara el JSON (``equipment.template``)."""
    eq = data.get("equipment") or {}
    tpl_raw = eq.get("template")
    tpl = str(tpl_raw).strip().lower() if tpl_raw else None
    model = to_equipment_model(data)
    # compat no copia el desplazamiento lateral de las boquillas radiales (EquipmentModel no lo tiene como tal):
    # se pasa a radial_offset, que es donde lo lee la geometría.
    by_id = {str(c.get("id")): c for c in data.get("components") or []}
    for nz in model.nozzles:
        comp = by_id.get(f"NOZZLE:{nz.key}")
        off = ((comp or {}).get("params") or {}).get("offset")
        if off is not None and nz.radial_offset.value is None and off.get("v") is not None:
            nz.radial_offset = _canon_traced(S.Length, off, "mm")
    return model, tpl


def load_equipment_payload(source: S.EquipmentModel | dict[str, Any] | str | Path) -> tuple[S.EquipmentModel, str | None]:
    """Carga un ``EquipmentModel`` tanto desde formato 1.x como desde la capa B. Devuelve ``(modelo, plantilla)``."""
    if isinstance(source, S.EquipmentModel):
        return source, None
    if isinstance(source, Path):
        data = json.loads(source.read_text(encoding="utf-8"))
    elif isinstance(source, str):
        txt = source.strip()
        if txt.startswith("{"):
            data = json.loads(txt)
        else:
            data = json.loads(Path(source).read_text(encoding="utf-8"))
    elif isinstance(source, dict):
        data = source
    else:
        raise TypeError(f"Tipo de modelo no soportado: {type(source)!r}")

    if isinstance(data, dict) and data.get("schema") == capas.MODEL_VERSION:
        return _canonical_to_equipment(data)
    return S.EquipmentModel.model_validate(data), None


def extraction_row_to_equipment_with_template(row: dict[str, Any]) -> tuple[S.EquipmentModel, str | None]:
    """Carga un ``EquipmentModel`` (y su ``ifc_template`` si viene) desde una fila de ``validated_extractions`` o
    ``modified_extractions`` (columna ``payload``) o desde un fichero (``json_path``)."""
    payload = row.get("payload")
    if isinstance(payload, dict):
        return load_equipment_payload(payload)
    if isinstance(payload, str) and payload.strip():
        return load_equipment_payload(json.loads(payload))
    jpath = row.get("json_path")
    if jpath:
        return load_equipment_payload(Path(str(jpath)))
    raise ValueError("La fila no contiene payload ni json_path")


def extraction_row_to_equipment(row: dict[str, Any]) -> S.EquipmentModel:
    """Carga un ``EquipmentModel`` desde una fila de ``validated_extractions`` o ``modified_extractions``."""
    model, _ = extraction_row_to_equipment_with_template(row)
    return model

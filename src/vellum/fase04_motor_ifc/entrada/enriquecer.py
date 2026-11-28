"""Completa el modelo con las etiquetas del equipo (``equipment``) y la plantilla de su perfil (``processing_profiles``),
sin sobrescribir nunca un valor que ya trae el JSON.

Viene de hack-tc03: ``enrich_equipment_from_bronze`` de ``ga2model/ifc/tables.py`` (allí leía ``bronze.equipment`` y
``ref.processing_profiles``; en vellum son ``public.equipment`` y ``public.processing_profiles``).
"""
from __future__ import annotations

from typing import Any

from vellum.core.contrato import esquema as S

_EQ_CLASS_MAP = {
    "VERTICAL_VESSEL": S.EquipmentType.VERTICAL_VESSEL,
    "HORIZONTAL_VESSEL": S.EquipmentType.HORIZONTAL_VESSEL,
    "COLUMN": S.EquipmentType.COLUMN,
    "TANK": S.EquipmentType.STORAGE_TANK,
    "STORAGE_TANK": S.EquipmentType.STORAGE_TANK,
    "HEAT_EXCHANGER": S.EquipmentType.HEAT_EXCHANGER,
    "PUMP": S.EquipmentType.PUMP,
    "COMPRESSOR": S.EquipmentType.COMPRESSOR,
    "TURBINE": S.EquipmentType.OTHER,
    "OTHER": S.EquipmentType.OTHER,
}

_SUPPORT_CLASS_MAP = {
    "SKIRT": S.SupportType.SKIRT,
    "LEGS": S.SupportType.LEGS,
    "SADDLES": S.SupportType.SADDLES,
    "FLAT_BOTTOM_ANCHORED": S.SupportType.FLAT_BOTTOM,
    "FLAT_BOTTOM": S.SupportType.FLAT_BOTTOM,
    "BASEPLATE_SKID": S.SupportType.BASEPLATE,
    "BASEPLATE": S.SupportType.BASEPLATE,
    "LUGS": S.SupportType.LUGS,
}

_DESIGN_CODE_MAP = {
    "ASME_VIII": "ASME VIII",
    "EN_13445": "EN 13445",
    "API_650": "API 650",
    "API_610": "API 610",
    "API_617": "API 617",
}


def enrich_equipment_from_bronze(
    model: S.EquipmentModel,
    *,
    equipment_meta: dict[str, Any] | None = None,
    profile_meta: dict[str, Any] | None = None,
) -> tuple[S.EquipmentModel, str | None]:
    """Completa metadatos de clasificación y norma desde la fila de ``equipment`` y la de ``processing_profiles``
    sin sobrescribir nunca los valores ya extraídos en el JSON. Devuelve ``(modelo, ifc_template)``.
    """
    out = model.model_copy(deep=True)
    eq = equipment_meta or {}
    prof = profile_meta or {}
    eq_cls = str(eq.get("equipment_class") or "").strip().upper()
    if out.equipment_type.value in (None, S.EquipmentType.OTHER) and eq_cls in _EQ_CLASS_MAP:
        conf = float(eq.get("labels_confidence") or 0.85)
        out.equipment_type = S.EquipmentTypeField(
            value=_EQ_CLASS_MAP[eq_cls],
            confidence=max(0.0, min(1.0, conf)),
            method=S.Method.INFERRED,
        )
    sup_cls = str(eq.get("support_type") or "").strip().upper()
    if out.support.type.value is None and sup_cls in _SUPPORT_CLASS_MAP:
        out.support.type = S.SupportTypeField(
            value=_SUPPORT_CLASS_MAP[sup_cls],
            confidence=0.85,
            method=S.Method.INFERRED,
        )
    dcode = str(eq.get("design_code") or "").strip().upper()
    if out.design.code.value is None and dcode in _DESIGN_CODE_MAP:
        out.design.code = S.Text(
            value=_DESIGN_CODE_MAP[dcode],
            confidence=0.85,
            method=S.Method.INFERRED,
        )
    tpl_raw = prof.get("ifc_template")
    tpl = str(tpl_raw).strip().lower() if tpl_raw else None
    if tpl is None and eq_cls == "TURBINE":
        tpl = "rotating"
    return out, tpl

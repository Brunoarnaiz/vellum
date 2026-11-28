"""Correspondencias del modelo con el IFC: clase IFC por tipo de equipo y de pieza, qué campos y faults van en cada
pieza, el material de cada una y los colores del IFC de diferencias entre revisiones.

Viene de hack-tc03: la cabecera de ``ga2model/ifc/writer.py``.
"""
from __future__ import annotations

from typing import Any

from vellum.core.contrato import esquema as S
from vellum.core.contrato.esquema import EquipmentType
from vellum.core.contrato.faults import Fault, FaultReport

from ..geometria import Component


# clase IFC y tipo predefinido por tipo de equipo
EQUIPMENT_CLASS: dict[EquipmentType, tuple[str, str | None, str | None]] = {
    EquipmentType.VERTICAL_VESSEL: ("IfcTank", "PRESSUREVESSEL", None),
    EquipmentType.HORIZONTAL_VESSEL: ("IfcTank", "PRESSUREVESSEL", None),
    EquipmentType.COLUMN: ("IfcTank", "USERDEFINED", "COLUMN"),
    EquipmentType.STORAGE_TANK: ("IfcTank", "STORAGE", None),
    EquipmentType.HEAT_EXCHANGER: ("IfcHeatExchanger", "SHELLANDTUBE", None),
    EquipmentType.PUMP: ("IfcPump", "ENDSUCTION", None),
    EquipmentType.COMPRESSOR: ("IfcCompressor", "NOTDEFINED", None),
    EquipmentType.OTHER: ("IfcTank", "NOTDEFINED", None),
}

# clase IFC por tipo de pieza: (clase, predefined, object_type)
PART_CLASS: dict[str, tuple[str, str, str]] = {
    "shell": ("IfcBuildingElementPart", "USERDEFINED", "SHELL"),
    "cone": ("IfcBuildingElementPart", "USERDEFINED", "CONICAL_TRANSITION"),
    "head": ("IfcBuildingElementPart", "USERDEFINED", "HEAD"),
    "casing": ("IfcBuildingElementPart", "USERDEFINED", "CASING"),
    "coupling": ("IfcBuildingElementPart", "USERDEFINED", "COUPLING"),
    "nozzle": ("IfcPipeFitting", "USERDEFINED", "NOZZLE"),
    "skirt": ("IfcDiscreteAccessory", "USERDEFINED", "SKIRT"),
    "base_ring": ("IfcDiscreteAccessory", "ANCHORPLATE", ""),
    "saddle": ("IfcDiscreteAccessory", "USERDEFINED", "SADDLE"),
    "leg": ("IfcDiscreteAccessory", "USERDEFINED", "LEG"),
    "baseplate": ("IfcDiscreteAccessory", "USERDEFINED", "BASEPLATE"),
    "pedestal": ("IfcDiscreteAccessory", "USERDEFINED", "PEDESTAL"),
    "driver": ("IfcElectricMotor", "NOTDEFINED", ""),
    "platform": ("IfcSlab", "USERDEFINED", "PLATFORM"),
    "envelope": ("IfcBuildingElementPart", "USERDEFINED", "ENVELOPE"),
}

FIELD_PREFIX = {
    "shell": ("shell.",), "cone": ("shell.",), "skirt": ("support.skirt.", "support.type"),
    "base_ring": ("support.skirt.",), "saddle": ("support.saddles.", "support.type"),
    "leg": ("support.legs.", "support.type"), "baseplate": ("package.",), "casing": ("package.",),
    "driver": ("package.",), "coupling": ("package.",), "pedestal": ("package.",),
}
EQUIPMENT_PREFIX = ("tag", "title", "equipment_type", "design.", "weights.", "cog.", "conventions.")


def _prefixes_for(comp: Component | None) -> tuple[str, ...]:
    if comp is None:
        return EQUIPMENT_PREFIX
    if comp.kind == "nozzle":
        mark = comp.key.split(":", 1)[1]
        base = mark.split("#", 1)[0]
        return (f"nozzles[{mark}].", f"nozzles[{base}].") if base != mark else (f"nozzles[{mark}].",)
    if comp.kind == "head":
        return ("top_head." if comp.key.endswith("TOP") else "bottom_head.",)
    return FIELD_PREFIX.get(comp.kind, ())


def _fields_for(model_fields: dict[str, S.Traced], comp: Component | None) -> dict[str, S.Traced]:
    prefixes = _prefixes_for(comp)
    return {p: f for p, f in model_fields.items() if p.startswith(prefixes) and f.value is not None}


def _faults_for(fault_report: FaultReport | None, comp: Component | None) -> list[Fault]:
    if fault_report is None:
        return []
    prefixes = _prefixes_for(comp)
    if comp is None:
        return [flt for flt in fault_report.faults if flt.field is None or flt.field.startswith(prefixes)]
    return [
        flt for flt in fault_report.faults
        if flt.field is not None and (S.element_key(flt.field) == comp.key or flt.field.startswith(prefixes))
    ]


DIFF_COLORS: dict[str, tuple[float, float, float]] = {
    "UNCHANGED": (0.76, 0.78, 0.81),
    "MODIFIED": (0.96, 0.72, 0.10),
    "ADDED": (0.15, 0.75, 0.35),
    "RENAMED": (0.20, 0.62, 0.92),
    "REMOVED": (0.90, 0.18, 0.18),
    "PREVIOUS_POSITION": (0.90, 0.18, 0.18),
}


def _norm_diff_element(el: str) -> str:
    return {"TOP_HEAD": "HEAD:TOP", "BOTTOM_HEAD": "HEAD:BOTTOM", "BASE_PLATE": "BASE_RING"}.get(el, el)


def _diff_index(delta: Any) -> dict[str, dict[str, Any]]:
    prio = {"UNCHANGED": 0, "MODIFIED": 1, "RENAMED": 2, "ADDED": 3}
    kind_to_status = {"modified": "MODIFIED", "renamed": "RENAMED", "added": "ADDED"}
    by_comp: dict[str, dict[str, Any]] = {}
    removed_keys: list[str] = []
    for ch in delta.all_changes(include_pending=False):
        key = _norm_diff_element(ch.element)
        if ch.kind == "removed":
            removed_keys.append(key)
            continue
        status = kind_to_status.get(ch.kind, "MODIFIED")
        entry = by_comp.setdefault(key, {"status": "UNCHANGED", "messages": [], "disciplines": []})
        if prio[status] > prio[entry["status"]]:
            entry["status"] = status
        if ch.message and ch.message not in entry["messages"]:
            entry["messages"].append(ch.message)
        for d in getattr(ch, "disciplines", []) or []:
            if d not in entry["disciplines"]:
                entry["disciplines"].append(d)
    by_comp["__removed__"] = {"keys": sorted(set(removed_keys))}
    return by_comp


def _material_name(kind: str, design: S.Design) -> str:
    if kind == "head":
        return design.material_heads.value or design.material_shell.value or "ACERO"
    if kind == "nozzle":
        return design.material_nozzles.value or design.material_shell.value or "ACERO"
    if kind in ("skirt", "base_ring", "saddle", "leg"):
        return design.material_skirt.value or design.material_shell.value or "ACERO"
    return design.material_shell.value or "ACERO"

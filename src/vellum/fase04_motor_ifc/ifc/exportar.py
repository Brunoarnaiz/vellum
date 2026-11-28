"""Lo que se saca del IFC ya escrito: las filas de ``ifc_component_map`` (componente ↔ GlobalId ↔ puerto) y los
puertos listos para piping / P&ID.

Viene de hack-tc03: ``export_component_map`` y ``export_piping_ports`` de ``ga2model/ifc/writer.py``.
"""
from __future__ import annotations

from typing import Any

import ifcopenshell
import ifcopenshell.util.element as ue


def export_component_map(ifc: ifcopenshell.file, artifact_id: str) -> list[dict[str, Any]]:
    """Devuelve filas listas para ``ifc_component_map`` (sin ``equipment_id``, que pone quien guarda)."""
    equipment = [
        e for e in ifc.by_type("IfcDistributionElement")
        if not e.is_a("IfcPipeFitting") and not e.is_a("IfcElectricMotor") and ue.get_container(e) is not None
    ]
    rows: list[dict[str, Any]] = []
    for equip in equipment:
        port_by_nozzle: dict[str, str] = {}
        port_by_mark: dict[str, str] = {}
        for rel in getattr(equip, "IsNestedBy", []) or []:
            for p in rel.RelatedObjects:
                if not p.is_a("IfcDistributionPort"):
                    continue
                pset = ue.get_psets(p).get("GA2M_Port", {})
                if pset.get("NozzleGlobalId"):
                    port_by_nozzle[str(pset["NozzleGlobalId"])] = p.GlobalId
                if p.Name:
                    port_by_mark[str(p.Name)] = p.GlobalId
        rows.append({
            "artifact_id": artifact_id,
            "component_id": "ROOT",
            "ifc_global_id": equip.GlobalId,
            "ifc_entity_type": equip.is_a(),
            "port_global_id": None,
        })
        for part in ue.get_decomposition(equip):
            if part.is_a("IfcPort"):
                continue
            tag = getattr(part, "Tag", None) or part.GlobalId
            mark = str(tag).split(":", 1)[-1] if ":" in str(tag) else ""
            port_gid = port_by_nozzle.get(part.GlobalId) or (port_by_mark.get(mark) if mark else None)
            rows.append({
                "artifact_id": artifact_id,
                "component_id": str(tag),
                "ifc_global_id": part.GlobalId,
                "ifc_entity_type": part.is_a(),
                "port_global_id": port_gid,
            })
    return rows


def export_piping_ports(ifc: ifcopenshell.file) -> list[dict[str, Any]]:
    """Extrae todos los ``IfcDistributionPort`` listos para interconexión con Piping / P&ID."""
    out: list[dict[str, Any]] = []
    for p in ifc.by_type("IfcDistributionPort"):
        psets = ue.get_psets(p)
        gp = psets.get("GA2M_Port", {})
        sp = psets.get("Pset_DistributionPortTypePipe", {})
        out.append({
            "connection_key": gp.get("ConnectionKey") or p.Name,
            "port_global_id": p.GlobalId,
            "nozzle_global_id": gp.get("NozzleGlobalId"),
            "mark": gp.get("Mark") or p.Name,
            "nps": gp.get("NPS"),
            "dn": gp.get("DN"),
            "rating": gp.get("Rating"),
            "facing": gp.get("Facing"),
            "schedule": gp.get("Schedule"),
            "flange_type": gp.get("FlangeType"),
            "flange_standard": gp.get("FlangeStandard"),
            "connection_type": gp.get("ConnectionType") or "FLANGED",
            "flow": getattr(p, "FlowDirection", None),
            "face_xyz_mm": [gp.get("FaceX_mm"), gp.get("FaceY_mm"), gp.get("FaceZ_mm")],
            "direction": [gp.get("DirX"), gp.get("DirY"), gp.get("DirZ")],
            "piping_axis_length_mm": gp.get("PipingAxisLength_mm"),
            "nominal_diameter_mm": sp.get("NominalDiameter"),
            "outer_diameter_mm": sp.get("OuterDiameter"),
            "inner_diameter_mm": sp.get("InnerDiameter"),
            "wall_thickness_mm": sp.get("WallThickness"),
            "connected_equipment_tag": gp.get("ConnectedEquipmentTag"),
            "service": gp.get("Service"),
        })
    return out

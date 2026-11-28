"""G09 · Reglas IDS (Information Delivery Specification) con ``ifctester``: lo que el IFC promete en cada elemento
(identidad, datos de diseño, boquillas con marca, tamaño y clase, puertos y trazabilidad), con informe HTML opcional.

La especificación vive en ``ga2model.ids`` (junto a este fichero). ``build_ids`` la genera desde el código y
``write_ids`` la reescribe; ``run_ids`` usa el fichero si existe. Los nombres de psets (``GA2M_*``) son los que
escribe el motor IFC de la fase 04.

Viene de hack-tc03: la parte IDS de ``ga2model/ifc/validate.py`` y ``ga2model/ifc/ga2model.ids``.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import ifcopenshell

IDS_PATH = Path(__file__).with_name("ga2model.ids")


# --------------------------------------------------------------------------
# IDS
# --------------------------------------------------------------------------
def build_ids() -> Any:
    """Especificación IDS de lo que GA2MODEL promete en cada IFC."""
    from ifctester import ids

    spec_ids = ids.Ids(title="GA2MODEL — requisitos de información del IFC de equipos",
                       author="ga2model@indesia.org", version="1.0", date="2026-11-25",
                       purpose="Comprobar que el IFC generado lleva identidad, trazabilidad y puertos",
                       description="IndesIAHack 2026, reto TC03 (Técnicas Reunidas)")

    def spec(name, entity, reqs, predefined=None, min_occurs=0, desc=None):
        s = ids.Specification(name=name, minOccurs=min_occurs, ifcVersion=["IFC4", "IFC4X3_ADD2"], description=desc)
        s.applicability.append(ids.Entity(name=entity, predefinedType=predefined))
        for r in reqs:
            s.requirements.append(r)
        spec_ids.specifications.append(s)

    spec("Equipo con TAG y nombre", "IFCTANK",
         [ids.Attribute(name="Name"), ids.Attribute(name="Tag"),
          ids.Property(propertySet="GA2M_Equipment", baseName="Tag", dataType="IFCLABEL"),
          ids.Property(propertySet="GA2M_Equipment", baseName="Revision", dataType="IFCLABEL"),
          ids.Property(propertySet="GA2M_Traceability", baseName="SourceDocuments", dataType="IFCLABEL")])
    spec("Datos de diseño del recipiente", "IFCTANK",
         [ids.Property(propertySet="GA2M_DesignData", baseName="DesignPressure", dataType="IFCPRESSUREMEASURE",
                       cardinality="optional"),
          ids.Property(propertySet="GA2M_DesignData", baseName="DesignTemperature",
                       dataType="IFCTHERMODYNAMICTEMPERATUREMEASURE", cardinality="optional")])
    spec("Boquilla con marca, tamaño, clase y trazabilidad", "IFCPIPEFITTING",
         [ids.Attribute(name="ObjectType", value="NOZZLE"),
          ids.Property(propertySet="GA2M_Nozzle", baseName="Mark", dataType="IFCLABEL"),
          ids.Property(propertySet="GA2M_Nozzle", baseName="NPS", dataType="IFCREAL"),
          ids.Property(propertySet="GA2M_Nozzle", baseName="Rating", dataType="IFCINTEGER"),
          ids.Property(propertySet="GA2M_Traceability", baseName="ConfidenceMin",
                       dataType="IFCNORMALISEDRATIOMEASURE", cardinality="optional"),
          ids.Property(propertySet="GA2M_Traceability", baseName="ValidationStatus", dataType="IFCLABEL")],
         predefined="USERDEFINED")
    spec("Puerto de proceso por boquilla", "IFCDISTRIBUTIONPORT",
         [ids.Attribute(name="Name"), ids.Attribute(name="FlowDirection"),
          ids.Attribute(name="PredefinedType", value="PIPE"),
          ids.Property(propertySet="GA2M_Port", baseName="Mark", dataType="IFCLABEL"),
          ids.Property(propertySet="GA2M_Port", baseName="NozzleGlobalId", dataType="IFCLABEL")])
    spec("Piezas del recipiente trazadas", "IFCBUILDINGELEMENTPART",
         [ids.Attribute(name="ObjectType"),
          ids.Property(propertySet="GA2M_Traceability", baseName="ValidationStatus", dataType="IFCLABEL")])
    return spec_ids


def write_ids(path: str | Path = IDS_PATH) -> Path:
    build_ids().to_xml(str(path))
    return Path(path)


def run_ids(ifc: ifcopenshell.file, html_path: str | Path | None = None) -> dict[str, Any]:
    try:
        from ifctester import ids, reporter
    except ImportError:  # pragma: no cover
        return {"status": True, "skipped": "ifctester no instalado"}
    spec = ids.open(str(IDS_PATH)) if IDS_PATH.exists() else build_ids()
    spec.validate(ifc)
    rj = reporter.Json(spec)
    rj.report()
    res = rj.to_string() if hasattr(rj, "to_string") else None
    data = json.loads(res) if isinstance(res, str) else rj.results
    if html_path:
        rh = reporter.Html(spec)
        rh.report()
        rh.to_file(str(html_path))
    specs = data.get("specifications", [])
    return {"status": bool(data.get("status", False)), "total": len(specs),
            "passed": sum(1 for s in specs if s.get("status")),
            "failed": [s.get("name") for s in specs if not s.get("status")]}

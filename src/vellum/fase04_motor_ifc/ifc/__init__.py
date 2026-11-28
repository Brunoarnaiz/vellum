"""Escritura del IFC4 (conmutador IFC4X3) y GlobalId deterministas por TAG y pieza.

Viene de hack-tc03: ``ga2model/ifc/writer.py`` (partido) y ``guids.py``:

    escritor          IfcWriter y write_ifc: proyecto, sitio, equipo, piezas, puertos, materiales y psets
    representacion    colocaciones, estilos y geometría de cada pieza (paramétrica o teselada)
    propiedades       valores con medida, psets y la traza de cada pieza (GA2M_Traceability)
    correspondencias  clase IFC por equipo y pieza, campos y faults de cada pieza, materiales y colores de diff
    exportar          filas de ifc_component_map y puertos para piping
    (los GlobalId deterministas están en vellum.core.contrato.guids: también los usan G08 y el delta)
"""

from .escritor import GENERATOR, IfcWriter, write_ifc  # noqa: F401
from .exportar import export_component_map, export_piping_ports  # noqa: F401
from vellum.core.contrato.guids import NAMESPACE, element_guid, stabilize, stable_guid  # noqa: F401

"""G10 · Inspector geométrico de ida y vuelta (A09) sobre la malla real del IFC: posición, elevación, azimut y
dirección de boquillas, bridas, virola, TL-TL, fondos, faldón, anillo base, silletas, altura total y choques.

El ``Assembly`` esperado llega de la fase 04 como parámetro. La lectura del IFC a mallas, que comparten los cuatro
controles, está en ``vellum.fase05_validacion_ifc.lectura``.

Viene de hack-tc03: ``ga2model/ifc/inspector.py`` (y ``reader.py``, ahora en ``lectura``).
"""

from .inspector import InspectionCheck, InspectionReport, InspectionTolerances, inspect_ifc  # noqa: F401

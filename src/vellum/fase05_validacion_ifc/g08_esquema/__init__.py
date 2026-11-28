"""G08 · El IFC carga sin errores y cumple el esquema (más las comprobaciones propias del motor).

Viene de hack-tc03: la parte de esquema de ``ga2model/ifc/validate.py``.
"""

from .esquema import Check, ValidationReport, is_closed, schema_errors, validate_ifc  # noqa: F401

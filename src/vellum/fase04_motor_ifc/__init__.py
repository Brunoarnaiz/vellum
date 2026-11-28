"""Fase 04 · Motor IFC: JSON definitivo → ``extracted_fields`` por un lado e IFC4 por otro.

Entra: el JSON definitivo (o su última modificación aprobada por ingeniería).
Sale: los campos desglosados (``extracted_fields``, lo que consulta Datum) y el IFC4 en borrador.

Módulo suelto: ``cola`` (órdenes del motor: encolar una versión, reservarla, compilarla y cerrarla).
Viene de hack-tc03: ``ga2model/ifc_jobs.py`` y la parte de cola de ``ga2model/ifc/queue_worker.py``.
"""

"""Tramo IFC del orquestador: de cada versión del JSON definitivo al IFC validado y publicado en ``ifc_models``.

Encadena las fases 04 (compilar), 05 (G08–G11 y publicación) y 06 (delta con la revisión anterior), que no se
importan entre sí: lo que una necesita de otra se lo pasa este tramo.

    ordenes   una orden por versión del JSON, motor y esquema (al vuelo, sin cola); pendientes y revisión anterior
    proceso   procesar una orden: compilar → validar → delta → guardar
    ciclo     ejecutar una pasada: extracted_fields, órdenes pendientes y refresco de la publicación
    cli       python -m vellum ifc …

Uso::

    from vellum.core.almacen import conectar
    from vellum.core.orquestador.ifc import ejecutar
    ejecutar(conectar())          # compila lo pendiente y publica lo que pase los controles

Viene de hack-tc03: ``ga2model/ifc_jobs.py``, ``ga2model/ifc/queue_worker.py`` y el notebook
``databricks/notebooks/11_12_ifc_pipeline.py``. La cola persistente (``ops.ifc_jobs``: reservas, reintentos,
DEAD_LETTER) y ``ops.execution_gates`` llegan con la migración ``ops``.
"""
from vellum.core.orquestador.ifc.ciclo import ejecutar, pares_publicables, refrescar_publicacion  # noqa: F401
from vellum.core.orquestador.ifc.ordenes import (  # noqa: F401
    RevisionAnterior, fingerprint, nueva_orden, pendientes, revision_anterior, versiones,
)
from vellum.core.orquestador.ifc.proceso import Resultado, procesar  # noqa: F401

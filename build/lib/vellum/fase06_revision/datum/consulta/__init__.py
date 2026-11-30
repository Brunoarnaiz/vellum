"""Consulta exacta de los planos: del texto del ingeniero al campo de ``extracted_fields``, con su evidencia.

Lo que distingue se filtra de forma exacta; nada se aproxima por parecido:

* Identificadores (TAG, revisión, marca de boquilla) → coincidencia exacta contra los datos (``identificadores``).
* Concepto (qué dato) → diccionario cerrado con palabras discriminantes (``conceptos``). Si falta el discriminante se
  devuelven todos los del grupo en vez de elegir uno.
* Dato → la versión vigente de ``extracted_fields`` (``datos``), con su evidencia.
* Si no se llega al dato → búsqueda sin RAG en las tablas y el texto del documento de origen.

Viene de ``rag/`` de hack-tc03 sin el respaldo por vectores, el indexador (``extracted_fields`` lo escriben las
fases 03 y 04), el bucle de prueba ``rag/chat.py`` ni la CLI.

    from vellum.fase06_revision.datum.consulta import Consultor, DatosAlmacen, ejecutar
    ejecutar("consultar_campo", {"pregunta": "presión de diseño de 80V01"}, Consultor(DatosAlmacen(db)))
"""

from .consultor import Consultor
from .datos import Datos, DatosAlmacen, DatosMemoria, Version
from .herramientas import HERRAMIENTAS, REGLAS_CONSULTA, ejecutar, para_anthropic

__all__ = ["Consultor", "Datos", "DatosAlmacen", "DatosMemoria", "HERRAMIENTAS", "REGLAS_CONSULTA", "Version",
           "ejecutar", "para_anthropic"]

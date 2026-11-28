"""Desglose de cada versión del JSON definitivo en ``extracted_fields``: un elemento por campo, con su valor, unidad,
fuente y confianza.

Reparto con la fase 03: ella escribe la fila de la versión VALIDATED al guardarla (lleva los veredictos del juez y las
preguntas, que solo existen en ese momento). Aquí se rellenan las versiones que no tienen fila (las MODIFIED o un
relleno), con la misma función de ``core``: ``vellum.core.contrato.capas.desglose.extracted_fields_row``.

Viene de hack-tc03: ``rag/indice.py`` (el desglose en sí, ``to_extracted_fields`` y ``extracted_fields_row``, está en
``core``).
"""

from .indice import fila, pendientes, rellenar  # noqa: F401

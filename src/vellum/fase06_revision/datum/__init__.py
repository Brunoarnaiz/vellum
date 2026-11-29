"""Datum, el asistente: consulta exacta de campos con evidencia y cambios que solo se guardan al pulsar «Aplicar».
Opcional: el camino PDF → IFC no lo necesita.

    consulta/   del texto del ingeniero al campo de extracted_fields, con su evidencia (las 5 herramientas)
    modificaciones/  planificar y guardar cambios como versión nueva del JSON (las 3 herramientas)
    guias/      guías (skills) en Markdown: ficha de equipo, boquillas, evidencia, comparar revisiones, modificaciones
    catalogo    herramientas y guías en datum_tools: publicar, leer y ejecutar
    modelo      una vuelta en streaming (API de Anthropic o AI Gateway de Vercel, por vellum.core.ia)
    bucle       un turno: herramientas en paralelo, guías, coste y tope de contexto
    sesiones    conversaciones en datum_sessions
    turno       un turno de principio a fin (lo usan la CLI y la API)
    cli         python -m vellum datum publicar | catalogo | preguntar

Viene de hack-tc03: ``chat/``, ``chatbot/`` y ``rag/`` (tres carpetas para un solo asistente). Los adjuntos
(``adjuntos``) y ``crear_html`` (``html``) se usan desde su API (``vellum.fase06_revision.api``). Ver
docs/fases/06-revision.md.
"""

from .catalogo import Catalogo, Contexto, Fila, filas_codigo, leer, publicar
from .modelo import Modelo, modelos_disponibles
from .sesiones import Sesiones, historial_api
from .turno import turno

__all__ = ["Catalogo", "Contexto", "Fila", "Modelo", "Sesiones", "filas_codigo", "historial_api", "leer",
           "modelos_disponibles", "publicar", "turno"]

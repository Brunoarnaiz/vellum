"""Entrada de Vercel para la API de Datum: Vercel detecta FastAPI por la variable ``app`` de este fichero.

El código está en ``src/vellum/fase06_revision/api``; ``desplegar.sh`` copia el paquete ``vellum`` al lado de este
fichero antes de desplegar. En local: ``python -m vellum datum servir``.
"""

from vellum.fase06_revision.api.app import crear_app

app = crear_app()

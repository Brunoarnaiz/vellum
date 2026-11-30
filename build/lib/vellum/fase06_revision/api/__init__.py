"""HTTP de Datum para la web (streaming). Las lecturas y subidas de la web van directas a Supabase, no por aquí.

    from vellum.fase06_revision.api.app import crear_app
    app = crear_app()                     # uvicorn, Vercel o ``python -m vellum datum servir``

Viene de hack-tc03: la parte de chat de ``dashboard/server.py``.
"""

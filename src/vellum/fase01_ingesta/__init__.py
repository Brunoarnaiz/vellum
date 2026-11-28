"""Fase 01 · Ingesta: PDF → páginas, texto con coordenadas, tablas y clasificación del documento.

Entra: un PDF subido (Storage) y su fila de documento.
Sale: páginas, regiones, teselas, spans de texto, tablas detectadas y celdas; tipo de documento y revisión.

Módulos sueltos: ``registro`` (alta e identidad del documento), ``revisiones``, ``nombres`` y ``config``.
Viene de hack-tc03: ``ingest/`` (``register.py``, ``revisions.py``, ``naming.py``, ``config.py``).
"""

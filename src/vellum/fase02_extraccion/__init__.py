"""Fase 02 · Extracción: páginas y tablas → JSON crudo con cita (capa A, lecturas).

Entra: lo que deja la fase 01.
Sale: el JSON crudo, donde cada lectura cita página, caja y palabras del plano.

Módulos sueltos: ``perfiles``, ``evidencia``, ``evaluacion`` y el ``vocabulario.yaml``.
Viene de hack-tc03: ``extract/`` (``profiles.py``, ``evidence.py``, ``evaluate.py``, ``vocabulario.yaml``).
La verdad de evaluación (``extract/verdad/``) sale de planos reales y vive fuera de git, en ``data/``.
"""

"""Validadores de ingeniería: relaciones físicas y normativas entre campos del modelo (espesor mínimo por presión,
boquillas dentro de la carcasa, bridas y ratings de norma…) y el ajuste de confianza que sale de ellas.

Viene de hack-tc03: ``ga2model/validators/`` (``engineering.py`` → ``ingenieria.py``).
"""
from vellum.fase03_inferencia.validadores.ingenieria import (  # noqa: F401
    Finding, ValidationResult, apply_confidence, validate_model,
)

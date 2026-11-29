"""Catálogo de equipos sintéticos: cada uno con sus revisiones y la plantilla de hoja que lo dibuja."""
from __future__ import annotations

from collections.abc import Callable


def catalogo() -> list[tuple[str, list, Callable]]:
    from ..plantillas import columna
    from . import c1101

    c1 = c1101.construir()
    return [
        ("SYN-C-1101", [c1, c1101.revision_2(c1)], columna.dibujar),
    ]

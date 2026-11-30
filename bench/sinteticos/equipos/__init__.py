"""Catálogo de equipos sintéticos: cada uno con sus revisiones, la plantilla de hoja que lo dibuja y, si es una
variante con trampa, los faults que se esperan."""
from __future__ import annotations

from collections.abc import Callable


def catalogo(trampas: bool = True) -> list[tuple[str, list, Callable, list[dict] | None]]:
    from ..plantillas import columna
    from . import c1101
    from .trampas import TRAMPAS

    c1 = c1101.construir()
    out: list[tuple[str, list, Callable, list[dict] | None]] = [
        ("SYN-C-1101", [c1, c1101.revision_2(c1)], columna.dibujar, None),
    ]
    if trampas:
        for f in TRAMPAS:
            e, esperados = f()
            out.append((e.tag, [e], columna.dibujar, esperados))
    return out

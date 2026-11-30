"""Colocación de etiquetas en filas sin solapes (marca de boquilla + cota), como en un GA dibujado a mano."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Etiqueta:
    clave: str
    s: float  # posición deseada a lo largo de la fila (mm de hoja)
    ancho: float  # extensión a lo largo de la fila (mm de hoja)
    fila: int = 0
    s_final: float = 0.0


def empaquetar(items: list[Etiqueta], *, hueco=2.0, max_filas=8, desplazamiento_max=18.0) -> list[Etiqueta]:
    """Asigna a cada etiqueta la primera fila donde cabe cerca de su posición deseada.

    Si no cabe en ninguna fila sin moverse, se desplaza hasta ``desplazamiento_max`` mm dentro de la fila con
    menos ocupación cercana. Devuelve las etiquetas con ``fila`` y ``s_final`` rellenos.
    """
    filas: list[list[tuple[float, float]]] = [[] for _ in range(max_filas)]

    def libre(f: int, a: float, b: float) -> bool:
        return all(b + hueco <= x0 or a - hueco >= x1 for x0, x1 in filas[f])

    for it in sorted(items, key=lambda e: e.s):
        colocado = False
        for f in range(max_filas):
            a, b = it.s - it.ancho / 2, it.s + it.ancho / 2
            if libre(f, a, b):
                it.fila, it.s_final = f, it.s
                filas[f].append((a, b))
                colocado = True
                break
            for paso in range(1, int(desplazamiento_max) + 1):
                for d in (paso, -paso):
                    if libre(f, a + d, b + d):
                        it.fila, it.s_final = f, it.s + d
                        filas[f].append((a + d, b + d))
                        colocado = True
                        break
                if colocado:
                    break
            if colocado:
                break
        if not colocado:
            it.fila, it.s_final = max_filas - 1, it.s
            filas[max_filas - 1].append((it.s - it.ancho / 2, it.s + it.ancho / 2))
    return items

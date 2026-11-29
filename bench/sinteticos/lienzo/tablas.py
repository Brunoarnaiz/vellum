"""Tablas de plano: rejilla con celdas combinadas en horizontal, cabeceras de varias líneas y texto que se encoge
para caber. Es lo que el detector de tablas de la ingesta tiene que leer, así que la rejilla se dibuja entera."""
from __future__ import annotations

from dataclasses import dataclass

from .hoja import FINA, MEDIA, MUY_FINA, NEGRO, Hoja


@dataclass
class Celda:
    texto: str = ""
    span: int = 1
    alin: str = "c"  # i | c | d
    negrita: bool = False
    etiqueta: str | None = None
    color: tuple[float, float, float] | None = None


def _celda(c) -> Celda:
    return c if isinstance(c, Celda) else Celda(str(c) if c is not None else "")


def tabla(h: Hoja, x: float, y: float, anchos: list[float], filas: list[list], *, alto_fila=4.2, alto_texto=1.9,
          titulo: str | None = None, alto_titulo=5.0, grosor_ext=MEDIA, alto_min=1.25,
          altos: list[float] | None = None, color=NEGRO) -> tuple[float, float]:
    """Dibuja la tabla con su esquina superior izquierda en (x, y). Devuelve (x1, y1), la esquina inferior derecha.

    Cada fila es una lista de celdas (str o ``Celda``) cuyos ``span`` suman ``len(anchos)``. Un texto con «\\n»
    ocupa varias líneas dentro de la celda.
    """
    ancho = sum(anchos)
    yy = y
    if titulo:
        h.rect(x, yy, x + ancho, yy + alto_titulo, grosor=FINA, color=color)
        h.texto(x + ancho / 2, yy + alto_titulo / 2, titulo, alto=alto_texto * 1.15, ancla="cm", fuente="narb",
                color=color)
        yy += alto_titulo
    y_ini = yy
    bordes_x = [x]
    for w in anchos:
        bordes_x.append(bordes_x[-1] + w)
    for i, fila in enumerate(filas):
        celdas = [_celda(c) for c in fila]
        n_lineas = max((c.texto.count("\n") + 1 for c in celdas), default=1)
        hf = altos[i] if altos else max(alto_fila, n_lineas * alto_texto * 1.55 + 1.2)
        col = 0
        for c in celdas:
            x0 = bordes_x[col]
            x1 = bordes_x[min(col + c.span, len(anchos))]
            h.rect(x0, yy, x1, yy + hf, grosor=MUY_FINA, color=color)
            lineas = c.texto.split("\n")
            fuente = "narb" if c.negrita else "nar"
            disp = (x1 - x0) - 1.2
            at = alto_texto
            for s in lineas:
                while at > alto_min and h.ancho_texto(s, at, fuente) > disp:
                    at -= 0.05
            total = len(lineas) * at * 1.55
            for k, s in enumerate(lineas):
                cy = yy + hf / 2 - total / 2 + at * 1.55 * (k + 0.5)
                if c.alin == "i":
                    h.texto(x0 + 0.7, cy, s, alto=at, ancla="im", fuente=fuente, etiqueta=c.etiqueta,
                            color=c.color or color)
                elif c.alin == "d":
                    h.texto(x1 - 0.7, cy, s, alto=at, ancla="dm", fuente=fuente, etiqueta=c.etiqueta,
                            color=c.color or color)
                else:
                    h.texto((x0 + x1) / 2, cy, s, alto=at, ancla="cm", fuente=fuente, etiqueta=c.etiqueta,
                            color=c.color or color)
            col += c.span
        yy += hf
    h.rect(x, y if not titulo else y, x + ancho, yy, grosor=grosor_ext, color=color)
    if titulo:
        h.linea(x, y_ini, x + ancho, y_ini, grosor=grosor_ext, color=color)
    return x + ancho, yy

"""Vista a escala: pasa coordenadas de modelo (mm, x a la derecha, y arriba) a la hoja, con giro opcional.

Una columna tumbada como las de los GA de una EPC es una vista con ``giro=90``: la cota a lo largo del eje sube en el modelo y
avanza hacia la izquierda en la hoja.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from .hoja import CONTINUA, FINA, GRUESA, MUY_FINA, NEGRO, Hoja


@dataclass
class Vista:
    h: Hoja
    ox: float  # posición en la hoja (mm) del origen del modelo
    oy: float
    escala: float  # 1:escala
    giro: float = 0.0  # grados antihorarios del modelo sobre la hoja

    def __post_init__(self) -> None:
        a = math.radians(self.giro)
        self._c, self._s = math.cos(a), math.sin(a)

    def h_xy(self, x: float, y: float) -> tuple[float, float]:
        xr = x * self._c - y * self._s
        yr = x * self._s + y * self._c
        return self.ox + xr / self.escala, self.oy - yr / self.escala

    def mm(self, d: float) -> float:
        """Longitud de modelo → mm de hoja."""
        return d / self.escala

    def ang(self, a_modelo: float) -> float:
        """Ángulo de modelo (antihorario desde +x) → ángulo en la hoja."""
        return a_modelo + self.giro

    # ---------------------------------------------------------------- trazo en modelo
    def linea(self, x0, y0, x1, y1, grosor=FINA, color=NEGRO, patron=CONTINUA) -> None:
        self.h.linea(*self.h_xy(x0, y0), *self.h_xy(x1, y1), grosor=grosor, color=color, patron=patron)

    def polilinea(self, pts, grosor=FINA, color=NEGRO, patron=CONTINUA, cerrar=False, relleno=None) -> None:
        self.h.polilinea([self.h_xy(x, y) for x, y in pts], grosor=grosor, color=color, patron=patron,
                         cerrar=cerrar, relleno=relleno)

    def rect(self, x0, y0, x1, y1, **kw) -> None:
        self.polilinea([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], cerrar=True, **kw)

    def circulo(self, cx, cy, r, **kw) -> None:
        self.h.circulo(*self.h_xy(cx, cy), self.mm(r), **kw)

    def arco(self, cx, cy, r, a0, a1, **kw) -> None:
        self.h.arco(*self.h_xy(cx, cy), self.mm(r), self.ang(a0), self.ang(a1), **kw)

    def rayado(self, pts, *, paso=1.6, ang=45.0, grosor=MUY_FINA, color=NEGRO, huecos: list | None = None) -> None:
        """Rayado de un polígono de modelo, con el paso medido en la hoja."""
        poly = Polygon([self.h_xy(x, y) for x, y in pts])
        if huecos:
            poly = poly.difference(unary_union([Polygon([self.h_xy(x, y) for x, y in q]) for q in huecos]))
        rayar(self.h, poly, paso=paso, ang=ang, grosor=grosor, color=color)


def rayar(h: Hoja, poly, *, paso=1.6, ang=45.0, grosor=MUY_FINA, color=NEGRO) -> None:
    """Rayado de un polígono de shapely en coordenadas de hoja."""
    if poly.is_empty:
        return
    x0, y0, x1, y1 = poly.bounds
    d = math.hypot(x1 - x0, y1 - y0)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    a = math.radians(ang)
    ux, uy = math.cos(a), -math.sin(a)
    nx, ny = -uy, ux
    k = -d / 2
    while k <= d / 2:
        bx, by = cx + nx * k, cy + ny * k
        seg = LineString([(bx - ux * d, by - uy * d), (bx + ux * d, by + uy * d)]).intersection(poly)
        geoms = getattr(seg, "geoms", [seg])
        for g in geoms:
            if g.geom_type == "LineString" and g.length > 0.05:
                (sx, sy), (ex, ey) = g.coords[0], g.coords[-1]
                h.linea(sx, sy, ex, ey, grosor=grosor, color=color)
        k += paso


__all__ = ["Vista", "rayar", "GRUESA"]

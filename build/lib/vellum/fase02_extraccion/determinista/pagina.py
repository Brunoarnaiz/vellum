"""Geometría de la página: escala por la letra mediana, centros de cajas y el sistema de lectura de un texto girado.

Parte de ``vellum.fase02_extraccion.determinista`` (viene de ``extract/deterministic.py``)."""
from __future__ import annotations

import math


# ------------------------------------------------------------------ escala de la página
# Todas las distancias de las reglas están en «puntos de una página de referencia» con letra mediana de 9,5 pt (A1
# típico) y se escalan con la letra mediana real de cada página (pages.median_font_pt): la misma regla vale
# en un A4 (≈3,5 pt) que en un A0 (≈14 pt). La escala se fija al empezar cada página.
REF_FONT_PT = 9.5
_SCALE = 1.0


def set_scale(page: dict) -> float:
    global _SCALE
    f = page.get("median_font_pt")
    _SCALE = min(2.0, max(0.3, f / REF_FONT_PT)) if f and f > 0 else 1.0
    return _SCALE


def px(v: float) -> float:
    """Distancia de referencia → puntos de la página actual."""
    return v * _SCALE


# ------------------------------------------------------------------ utilidades
def center(b: dict) -> tuple[float, float]:
    return ((b["x0"] + b["x1"]) / 2, (b["y0"] + b["y1"]) / 2)


def text_frame(sp: dict):
    """Sistema de lectura del texto `sp`: x' a lo largo del texto, y' hacia abajo de sus letras. Con él, «misma
    fila», «encima» y «debajo» valen igual en vistas giradas 90°/180°/270° (columnas dibujadas tumbadas)."""
    a = math.radians(round((sp.get("angle_deg") or 0) / 90) * 90)
    d = (math.cos(a), -math.sin(a))          # dirección del texto (coordenadas de página, y hacia abajo)
    up = (d[1], -d[0])                        # hacia arriba de las letras
    def loc(s: dict) -> tuple[float, float]:
        x, y = center(s["bbox_pt"])
        return (x * d[0] + y * d[1], -(x * up[0] + y * up[1]))
    return loc


def _square(s: dict) -> bool:
    """Texto horizontal o girado un múltiplo de 90°. Una cota oblicua es radial, de una vista en sección circular."""
    a = (s.get("angle_deg") or 0) / 90
    return abs(a - round(a)) < 0.06


def _quarter(s: dict) -> int:
    return round((s.get("angle_deg") or 0) / 90) % 4


def _along(s: dict) -> float:
    """Largo del texto en su propia dirección."""
    b = s["bbox_pt"]
    return (b["x1"] - b["x0"]) if _quarter(s) % 2 == 0 else (b["y1"] - b["y0"])

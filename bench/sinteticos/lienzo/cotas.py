"""Cotas y llamadas en coordenadas de hoja (mm, y hacia abajo).

Todas siguen ISO 129: líneas de referencia con hueco de 1 mm al objeto y 1,5 mm de exceso, flechas rellenas y
texto encima de la línea de cota, girado con ella y siempre legible (de abajo arriba o de izquierda a derecha).
"""
from __future__ import annotations

import math

from .hoja import AZUL, FINA, MUY_FINA, Hoja


def _ang(x0, y0, x1, y1) -> float:
    """Ángulo antihorario en la hoja de p0 → p1."""
    return math.degrees(math.atan2(-(y1 - y0), x1 - x0))


def legible(ang: float) -> float:
    """Normaliza un ángulo de texto a (-90, 90] para que no quede cabeza abajo."""
    a = (ang + 180.0) % 360.0 - 180.0
    if a > 90.0:
        a -= 180.0
    elif a <= -90.0:
        a += 180.0
    return a


def cota(h: Hoja, p1, p2, desplaz: float, texto: str, *, alto=2.5, color=AZUL, extension=True,
         flechas=True, texto_fuera: bool = False, etiqueta: str | None = None, hueco=1.0, exceso=1.5) -> None:
    """Cota alineada entre p1 y p2, desplazada ``desplaz`` mm a la izquierda de p1 → p2."""
    (x1, y1), (x2, y2) = p1, p2
    L = math.hypot(x2 - x1, y2 - y1)
    if L < 1e-6:
        return
    ux, uy = (x2 - x1) / L, (y2 - y1) / L
    nx, ny = uy, -ux  # izquierda de p1→p2 en la hoja (y hacia abajo)
    a1 = (x1 + nx * desplaz, y1 + ny * desplaz)
    a2 = (x2 + nx * desplaz, y2 + ny * desplaz)
    s = 1.0 if desplaz >= 0 else -1.0
    if extension and abs(desplaz) > hueco:
        for (px, py), (qx, qy) in ((p1, a1), (p2, a2)):
            h.linea(px + nx * hueco * s, py + ny * hueco * s, qx + nx * exceso * s, qy + ny * exceso * s,
                    grosor=MUY_FINA, color=color)
    h.linea(*a1, *a2, grosor=MUY_FINA, color=color)
    ang = _ang(*a1, *a2)
    if flechas:
        if L > 7:
            h.flecha(*a1, ang + 180, color=color)
            h.flecha(*a2, ang, color=color)
        else:  # cota corta: flechas por fuera
            h.flecha(*a1, ang, color=color)
            h.flecha(*a2, ang + 180, color=color)
            h.linea(a1[0] - ux * 4, a1[1] - uy * 4, *a1, grosor=MUY_FINA, color=color)
            h.linea(*a2, a2[0] + ux * 4, a2[1] + uy * 4, grosor=MUY_FINA, color=color)
    ta = legible(ang)
    mx, my = (a1[0] + a2[0]) / 2, (a1[1] + a2[1]) / 2
    # el texto va encima de la línea según su sentido de lectura
    tr = math.radians(ta)
    off = 0.8
    px, py = -math.sin(tr), -math.cos(tr)  # normal "arriba" del texto
    if texto_fuera:
        mx, my = a2[0] + ux * (h.ancho_texto(texto, alto) / 2 + 3), a2[1] + uy * (h.ancho_texto(texto, alto) / 2 + 3)
    h.texto(mx + px * off, my + py * off, texto, alto=alto, ang=ta, ancla="cb", color=color, etiqueta=etiqueta)


def cadena(h: Hoja, puntos, desplaz: float, textos: list[str], **kw) -> None:
    """Cotas encadenadas sobre la misma línea: ``textos[i]`` acota puntos[i] → puntos[i+1]."""
    etiquetas = kw.pop("etiquetas", None) or [None] * len(textos)
    for i, t in enumerate(textos):
        cota(h, puntos[i], puntos[i + 1], desplaz, t, etiqueta=etiquetas[i], **kw)


def diametro(h: Hoja, cx, cy, r, ang: float, texto: str, *, alto=2.5, color=AZUL, etiqueta=None) -> None:
    a = math.radians(ang)
    ux, uy = math.cos(a), -math.sin(a)
    p1 = (cx - ux * r, cy - uy * r)
    p2 = (cx + ux * r, cy + uy * r)
    h.linea(*p1, *p2, grosor=MUY_FINA, color=color)
    h.flecha(*p1, ang + 180, color=color)
    h.flecha(*p2, ang, color=color)
    ta = legible(ang)
    tr = math.radians(ta)
    h.texto(cx + ux * r * 0.45 - math.sin(tr) * 0.8, cy + uy * r * 0.45 - math.cos(tr) * 0.8, texto, alto=alto,
            ang=ta, ancla="cb", color=color, etiqueta=etiqueta)


def angular(h: Hoja, cx, cy, r, a0, a1, texto: str, *, alto=2.3, color=AZUL, etiqueta=None) -> None:
    h.arco(cx, cy, r, a0, a1, grosor=MUY_FINA, color=color)
    for a, d in ((a0, -1), (a1, 1)):
        ar = math.radians(a)
        h.flecha(cx + r * math.cos(ar), cy - r * math.sin(ar), a + 90 * d, color=color)
    am = math.radians((a0 + a1) / 2)
    h.texto(cx + (r + 1.5) * math.cos(am), cy - (r + 1.5) * math.sin(am), texto, alto=alto,
            ang=legible((a0 + a1) / 2 - 90), ancla="cb", color=color, etiqueta=etiqueta)


def llamada(h: Hoja, pts, texto: str = "", *, alto=2.5, color=AZUL, flecha=True, punto=False,
            etiqueta=None, ancla: str | None = None, fuente="nar") -> tuple[float, float, float, float] | None:
    """Línea de llamada: flecha (o punto) en pts[0] y texto horizontal al final, a la izquierda o derecha."""
    h.polilinea(pts, grosor=MUY_FINA, color=color)
    (x0, y0), (x1, y1) = pts[0], pts[1]
    if flecha:
        h.flecha(x0, y0, _ang(x1, y1, x0, y0), color=color)
    elif punto:
        h.circulo(x0, y0, 0.45, grosor=MUY_FINA, color=color, relleno=color)
    if not texto:
        return None
    xe, ye = pts[-1]
    xp = pts[-2][0]
    der = xe >= xp
    a = ancla or ("im" if der else "dm")
    return h.texto(xe + (1.0 if der else -1.0), ye, texto, alto=alto, ancla=a, color=color, etiqueta=etiqueta,
                   fuente=fuente)

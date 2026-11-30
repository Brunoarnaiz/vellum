"""Símbolos de plano: globos (boquilla, marca, revisión, soldadura), rosa de orientación, nubes, cortes, roturas,
centro de gravedad y símbolos de soldadura. Coordenadas de hoja en mm."""
from __future__ import annotations

import math

from .hoja import AZUL, FINA, GRUESA, MEDIA, MUY_FINA, NEGRO, ROJO, Hoja


def globo_hex(h: Hoja, x, y, texto: str, *, alto=2.5, color=AZUL, etiqueta=None) -> float:
    """Hexágono de marca de boquilla (como en los GA de una EPC), con el texto centrado. Devuelve el semiancho."""
    w = max(h.ancho_texto(texto, alto) / 2 + 1.6, alto * 1.25)
    r = alto * 1.25
    pts = [(x - w, y), (x - w + r * 0.55, y - r), (x + w - r * 0.55, y - r), (x + w, y), (x + w - r * 0.55, y + r),
           (x - w + r * 0.55, y + r)]
    h.polilinea(pts, grosor=FINA, color=color, cerrar=True)
    h.texto(x, y, texto, alto=alto, ancla="cm", color=color, etiqueta=etiqueta)
    return w


def globo_circulo(h: Hoja, x, y, texto: str, *, alto=2.3, color=NEGRO, etiqueta=None) -> float:
    r = max(h.ancho_texto(texto, alto) / 2 + 1.1, alto * 0.95)
    h.circulo(x, y, r, grosor=FINA, color=color)
    h.texto(x, y, texto, alto=alto, ancla="cm", color=color, etiqueta=etiqueta)
    return r


def triangulo_rev(h: Hoja, x, y, texto: str, *, alto=2.0, color=ROJO) -> None:
    s = alto * 2.3
    pts = [(x, y - s * 0.62), (x + s / 2, y + s * 0.32), (x - s / 2, y + s * 0.32)]
    h.polilinea(pts, grosor=FINA, color=color, cerrar=True)
    h.texto(x, y + s * 0.12, texto, alto=alto * 0.8, ancla="cm", color=color)


def rombo(h: Hoja, x, y, texto: str, *, alto=2.0, color=NEGRO) -> None:
    s = alto * 1.6
    h.polilinea([(x, y - s), (x + s, y), (x, y + s), (x - s, y)], grosor=FINA, color=color, cerrar=True)
    h.texto(x, y, texto, alto=alto * 0.85, ancla="cm", color=color)


def cuadrado(h: Hoja, x, y, texto: str, *, alto=2.0, color=NEGRO) -> None:
    s = alto * 1.1
    h.rect(x - s, y - s, x + s, y + s, grosor=FINA, color=color)
    h.texto(x, y, texto, alto=alto * 0.85, ancla="cm", color=color)


def nube(h: Hoja, x0, y0, x1, y1, *, paso=4.0, color=ROJO) -> None:
    """Nube de revisión: arcos de radio ``paso/2`` a lo largo del rectángulo."""
    def lado(ax, ay, bx, by):
        L = math.hypot(bx - ax, by - ay)
        n = max(1, int(L / paso))
        ux, uy = (bx - ax) / L, (by - ay) / L
        for i in range(n):
            cx = ax + ux * (i + 0.5) * L / n
            cy = ay + uy * (i + 0.5) * L / n
            r = L / n / 2
            base = math.degrees(math.atan2(-uy, ux))
            pts = []
            for k in range(9):
                t = math.radians(base + 180 - 180 * k / 8)
                pts.append((cx + r * math.cos(t), cy - r * math.sin(t)))
            h.polilinea(pts, grosor=FINA, color=color)
    # recorrido en sentido horario en pantalla: así cada arco abomba hacia fuera
    lado(x0, y0, x1, y0)
    lado(x1, y0, x1, y1)
    lado(x1, y1, x0, y1)
    lado(x0, y1, x0, y0)


def rosa(h: Hoja, x, y, r=9.0, *, norte_planta: bool = True, cero=0.0, horario=True) -> None:
    """Rosa de orientación: 0° arriba y ángulos en el sentido indicado, con «PLANT NORTH»."""
    h.circulo(x, y, r * 0.35, grosor=FINA)
    for k in range(8):
        a = math.radians(90 - k * 45)
        L = r if k % 2 == 0 else r * 0.55
        h.polilinea([(x + math.cos(a + 0.18) * r * 0.2, y - math.sin(a + 0.18) * r * 0.2),
                     (x + math.cos(a) * L, y - math.sin(a) * L),
                     (x + math.cos(a - 0.18) * r * 0.2, y - math.sin(a - 0.18) * r * 0.2)],
                    grosor=FINA, cerrar=True, relleno=NEGRO if k % 2 == 0 else None)
    marcas = [(0, "0°"), (90, "90°"), (180, "180°"), (270, "270°")]
    for a_plano, s in marcas:
        a = math.radians(90 - (a_plano if horario else -a_plano) - cero)
        h.texto(x + math.cos(a) * (r + 2.6), y - math.sin(a) * (r + 2.6), s, alto=2.2, ancla="cm")
    if norte_planta:
        h.texto(x + 2, y - r - 6.5, "PLANT", alto=1.6, ancla="ib")
        h.texto(x + 2, y - r - 4.5, "NORTH", alto=1.6, ancla="ib")


def corte(h: Hoja, x0, y0, x1, y1, letra: str, *, color=NEGRO, alto=4.0) -> None:
    """Traza de corte A-A con flechas hacia la izquierda de p0 → p1."""
    h.linea(x0, y0, x1, y1, grosor=FINA, color=color, patron=(12.0, 1.5, 1.5, 1.5))
    L = math.hypot(x1 - x0, y1 - y0)
    ux, uy = (x1 - x0) / L, (y1 - y0) / L
    nx, ny = uy, -ux
    for px, py in ((x0, y0), (x1, y1)):
        h.linea(px, py, px + nx * 6, py + ny * 6, grosor=GRUESA, color=color)
        ang = math.degrees(math.atan2(-ny, nx))
        h.flecha(px + nx * 6, py + ny * 6, ang, largo=3.5, ancho=1.6, color=color)
        h.texto(px + nx * 9.5, py + ny * 9.5, letra, alto=alto, ancla="cm", fuente="sanb", color=color)


def rotura(h: Hoja, x0, y0, x1, y1, *, color=NEGRO) -> None:
    """Línea de rotura en zigzag entre p0 y p1."""
    L = math.hypot(x1 - x0, y1 - y0)
    ux, uy = (x1 - x0) / L, (y1 - y0) / L
    nx, ny = uy, -ux
    m = 0.5
    pts = [(x0 - ux * 2, y0 - uy * 2), (x0 + ux * L * (m - 0.06), y0 + uy * L * (m - 0.06)),
           (x0 + ux * L * (m - 0.02) + nx * 3, y0 + uy * L * (m - 0.02) + ny * 3),
           (x0 + ux * L * (m + 0.02) - nx * 3, y0 + uy * L * (m + 0.02) - ny * 3),
           (x0 + ux * L * (m + 0.06), y0 + uy * L * (m + 0.06)), (x1 + ux * 2, y1 + uy * 2)]
    h.polilinea(pts, grosor=MUY_FINA, color=color)


def cdg(h: Hoja, x, y, r=2.2) -> None:
    """Símbolo de centro de gravedad: círculo con cuartos alternos rellenos."""
    h.circulo(x, y, r, grosor=FINA)
    for a0 in (0, 180):
        pts = [(x, y)] + [(x + r * math.cos(math.radians(a0 + k * 11.25)), y - r * math.sin(math.radians(a0 + k * 11.25)))
                          for k in range(9)]
        h.polilinea(pts, grosor=MUY_FINA, cerrar=True, relleno=NEGRO)


def soldadura(h: Hoja, x, y, ang_flecha: float, garganta: str, *, todo_alrededor=False, color=NEGRO,
              largo=9.0, ref=10.0) -> None:
    """Símbolo de soldadura en ángulo (ISO 2553 simplificado): flecha, línea de referencia y triángulo."""
    a = math.radians(ang_flecha)
    ex, ey = x + math.cos(a) * largo, y - math.sin(a) * largo
    h.linea(x, y, ex, ey, grosor=MUY_FINA, color=color)
    h.flecha(x, y, ang_flecha + 180, color=color)
    d = 1 if math.cos(a) >= 0 else -1
    h.linea(ex, ey, ex + d * ref, ey, grosor=MUY_FINA, color=color)
    tx = ex + d * ref * 0.45
    h.polilinea([(tx - 1.4, ey), (tx - 1.4, ey - 2.8), (tx + 1.4, ey)], grosor=MUY_FINA, color=color, cerrar=True)
    h.texto(tx - 2.2, ey - 0.6, garganta, alto=1.8, ancla="db", color=color)
    if todo_alrededor:
        h.circulo(ex, ey, 1.1, grosor=MUY_FINA, color=color)


def ejes_cruz(h: Hoja, x, y, r, *, color=NEGRO, ang=0.0) -> None:
    """Cruz de ejes de un círculo (línea de eje)."""
    a = math.radians(ang)
    for b in (a, a + math.pi / 2):
        h.linea(x - math.cos(b) * r, y + math.sin(b) * r, x + math.cos(b) * r, y - math.sin(b) * r,
                grosor=MUY_FINA, color=color, patron=(8.0, 1.2, 1.2, 1.2))


def flecha_norte(h: Hoja, x, y, alto=10.0) -> None:
    h.linea(x, y + alto / 2, x, y - alto / 2, grosor=FINA)
    h.flecha(x, y - alto / 2, 90, largo=3.0, ancho=1.6)
    h.texto(x, y - alto / 2 - 2, "N", alto=3.0, ancla="cb", fuente="sanb")


__all__ = ["globo_hex", "globo_circulo", "triangulo_rev", "rombo", "cuadrado", "nube", "rosa", "corte", "rotura",
           "cdg", "soldadura", "ejes_cruz", "flecha_norte", "MEDIA"]

"""Piezas dibujadas en una ``Vista``: bridas proyectadas, elipses, pernos, pescantes y muñones.

Todo en coordenadas de modelo. Una brida de cara circular cuyo eje forma un ángulo con el plano de la vista se
proyecta como una elipse; aquí se dibuja así, sin atajos, para que el alzado sea una proyección real.
"""
from __future__ import annotations

import math

from ..lienzo.hoja import FINA, GRUESA, MEDIA, MUY_FINA, NEGRO, OCULTA
from ..lienzo.vista import Vista


def elipse(v: Vista, cx, cy, rx, ry, *, grosor=FINA, patron=(), color=NEGRO, n=48, relleno=None) -> None:
    if rx < 0.05 * ry:
        v.linea(cx, cy - ry, cx, cy + ry, grosor=grosor, patron=patron, color=color)
        return
    pts = [(cx + rx * math.cos(2 * math.pi * k / n), cy + ry * math.sin(2 * math.pi * k / n)) for k in range(n)]
    v.polilinea(pts, grosor=grosor, patron=patron, color=color, cerrar=True, relleno=relleno)


def brida_perfil_x(v: Vista, x_cara: float, z: float, sentido: float, coseno: float, od_brida: float,
                   espesor: float, od_tubo: float, cubo: float, *, oculta=False, bcd=0.0, n_pernos=0,
                   d_perno=0.0, ciega=False, grosor=MEDIA) -> None:
    """Brida de boquilla radial vista en alzado.

    ``x_cara``: coordenada lateral de la cara de brida; ``sentido`` = ±1 hacia donde apunta la boquilla en x;
    ``coseno``: |cos| del ángulo entre el eje de la boquilla y el plano de la vista (escorzo de la cara).
    """
    pat = OCULTA if oculta else ()
    R = od_brida / 2
    rx = R * abs(coseno)
    x_dorso = x_cara - sentido * espesor * (1 - abs(coseno)) if abs(coseno) < 0.999 else x_cara
    if ciega:
        x_ext = x_cara + sentido * espesor * 0.9 * (1 - abs(coseno))
        elipse(v, x_ext, z, rx, R, grosor=grosor, patron=pat)
        v.linea(x_cara, z + R, x_ext, z + R, grosor=grosor, patron=pat)
        v.linea(x_cara, z - R, x_ext, z - R, grosor=grosor, patron=pat)
    elipse(v, x_cara, z, rx, R, grosor=grosor, patron=pat)
    if abs(coseno) < 0.999:
        elipse(v, x_dorso, z, rx, R, grosor=FINA, patron=pat)
        v.linea(x_cara, z + R, x_dorso, z + R, grosor=grosor, patron=pat)
        v.linea(x_cara, z - R, x_dorso, z - R, grosor=grosor, patron=pat)
        # cubo cónico
        x_cubo = x_dorso - sentido * cubo * (1 - abs(coseno))
        rh = max(od_tubo / 2 * 1.25, od_tubo / 2 + 6)
        v.linea(x_dorso, z + rh, x_cubo, z + od_tubo / 2, grosor=FINA, patron=pat)
        v.linea(x_dorso, z - rh, x_cubo, z - od_tubo / 2, grosor=FINA, patron=pat)
    if n_pernos and abs(coseno) > 0.75 and not oculta:
        for k in range(n_pernos):
            a = 2 * math.pi * (k + 0.5) / n_pernos  # taladros a caballo de los ejes
            elipse(v, x_cara + bcd / 2 * math.cos(a) * abs(coseno), z + bcd / 2 * math.sin(a), d_perno / 2 * abs(coseno),
                   d_perno / 2, grosor=MUY_FINA, n=16)
        elipse(v, x_cara, z, od_tubo / 2 * abs(coseno) * 0.85, od_tubo / 2 * 0.85, grosor=FINA)


def brida_axial(v: Vista, x: float, z_cara: float, sentido_z: float, od_brida: float, espesor: float,
                od_tubo: float, cubo: float, *, oculta=False, ciega=False, grosor=MEDIA) -> None:
    """Brida de boquilla axial (eje vertical en el modelo) vista de canto: rectángulo + cubo."""
    pat = OCULTA if oculta else ()
    R = od_brida / 2
    z_dorso = z_cara - sentido_z * espesor
    v.rect(x - R, z_dorso, x + R, z_cara, grosor=grosor, patron=pat)
    if ciega:
        v.rect(x - R, z_cara, x + R, z_cara + sentido_z * espesor * 0.9, grosor=grosor, patron=pat)
    rh = max(od_tubo / 2 * 1.25, od_tubo / 2 + 6)
    z_cubo = z_dorso - sentido_z * cubo
    v.linea(x - rh, z_dorso, x - od_tubo / 2, z_cubo, grosor=FINA, patron=pat)
    v.linea(x + rh, z_dorso, x + od_tubo / 2, z_cubo, grosor=FINA, patron=pat)


def tubo_x(v: Vista, x0, x1, z, od, *, oculta=False, grosor=FINA) -> None:
    pat = OCULTA if oculta else ()
    v.linea(x0, z + od / 2, x1, z + od / 2, grosor=grosor, patron=pat)
    v.linea(x0, z - od / 2, x1, z - od / 2, grosor=grosor, patron=pat)


def tubo_z(v: Vista, x, z0, z1, od, *, oculta=False, grosor=FINA) -> None:
    pat = OCULTA if oculta else ()
    v.linea(x - od / 2, z0, x - od / 2, z1, grosor=grosor, patron=pat)
    v.linea(x + od / 2, z0, x + od / 2, z1, grosor=grosor, patron=pat)


def pescante(v: Vista, x_cara: float, z: float, sentido: float, R: float, *, grosor=FINA) -> None:
    """Pescante de boca de hombre en alzado: poste junto a la brida y brazo sobre la tapa."""
    xp = x_cara - sentido * 60
    zp = z + R + 120
    v.linea(xp, z - R * 0.3, xp, zp + 250, grosor=grosor)
    v.linea(xp + 30 * sentido, z - R * 0.3, xp + 30 * sentido, zp + 220, grosor=grosor)
    v.linea(xp, zp + 250, x_cara + sentido * 120, zp + 250, grosor=grosor)
    v.linea(x_cara + sentido * 120, zp + 250, x_cara + sentido * 120, z + R * 0.2, grosor=MUY_FINA)


def munon(v: Vista, x_sup: float, z: float, sentido: float, od: float, largo: float) -> None:
    """Muñón de izado (tubo con disco final) en perfil."""
    x1 = x_sup + sentido * largo
    tubo_x(v, x_sup, x1, z, od, grosor=MEDIA)
    v.rect(min(x1, x1 + sentido * 25), z - od * 0.75, max(x1, x1 + sentido * 25), z + od * 0.75, grosor=MEDIA)
    v.linea(x_sup - sentido * 40, z, x1 + sentido * 60, z, grosor=MUY_FINA, patron=(8.0, 1.2, 1.2, 1.2))


__all__ = ["elipse", "brida_perfil_x", "brida_axial", "tubo_x", "tubo_z", "pescante", "munon", "GRUESA"]

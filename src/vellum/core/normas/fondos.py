"""Perfiles de fondos por revolución.

Cada perfil es una polilínea ``(r, z)`` desde el borde ``(R, 0)`` hasta el
vértice ``(0, h)``, con ``z`` hacia fuera del recipiente. Se calcula para el
diámetro de la superficie que se quiera (exterior para el 3D, interior para la
capacidad).

Tipos (D = diámetro de la superficie perfilada):

* elíptico 2:1 ............ semieje menor D/4
* semiesférico ............ R
* toriesférico ASME F&D ... Rc = D, rk = 0,06 D
* toriesférico 80:10 ...... Rc = 0,8 D, rk = 0,10 D
* Klöpper (DIN 28011) ..... Rc = D, rk = 0,10 D
* Korbbogen (DIN 28013) ... Rc = 0,8 D, rk = 0,154 D
* cónico .................. semiángulo α (y diámetro menor opcional)
* plano ................... espesor t
* techo cónico (API 650) .. pendiente 1:16 por defecto
* techo de domo ........... casquete esférico, Rc = D por defecto
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from vellum.core.contrato.esquema import HeadType

TORI_RATIOS: dict[HeadType, tuple[float, float]] = {
    HeadType.TORISPHERICAL_ASME: (1.0, 0.06),
    HeadType.TORISPHERICAL_80_10: (0.8, 0.10),
    HeadType.KLOPPER: (1.0, 0.10),
    HeadType.KORBBOGEN: (0.8, 0.154),
}


@dataclass
class HeadProfile:
    type: HeadType
    diameter: float
    depth: float
    points: np.ndarray  # (n, 2): r, z desde (R, 0) hasta (0, h)

    def volume(self) -> float:
        """Volumen encerrado entre el plano z=0 y la superficie (mm³ si la entrada es mm)."""
        return revolved_volume(self.points)

    def z_at(self, r: float) -> float:
        """Altura de la superficie a radio ``r`` (0 ≤ r ≤ R)."""
        pts = self.points
        rs, zs = pts[:, 0], pts[:, 1]
        r = min(max(r, 0.0), float(rs.max()))
        # r decrece monótonamente a lo largo del perfil (salvo tramos verticales)
        order = np.argsort(rs, kind="stable")
        return float(np.interp(r, rs[order], zs[order]))


def revolved_volume(points: np.ndarray) -> float:
    r, z = points[:, 0], points[:, 1]
    dz = np.diff(z)
    r2 = (r[:-1] ** 2 + r[:-1] * r[1:] + r[1:] ** 2) / 3.0  # tronco de cono exacto por tramo
    return float(abs(np.sum(math.pi * r2 * dz)))


def _ellipse(R: float, b: float, n: int) -> np.ndarray:
    t = np.linspace(0.0, math.pi / 2, n)
    return np.column_stack([R * np.cos(t), b * np.sin(t)])


def _torispherical(R: float, Rc: float, rk: float, n: int) -> np.ndarray:
    a = R - rk
    if Rc - rk <= a:
        raise ValueError(f"toriesférico imposible: Rc={Rc:.1f} rk={rk:.1f} R={R:.1f}")
    zc = -math.sqrt((Rc - rk) ** 2 - a ** 2)  # centro de la corona
    phi_t = math.atan2(-zc, a)
    nk = max(4, n // 3)
    phi = np.linspace(0.0, phi_t, nk)
    knuckle = np.column_stack([a + rk * np.cos(phi), rk * np.sin(phi)])
    psi = np.linspace(phi_t, math.pi / 2, n - nk + 1)[1:]
    crown = np.column_stack([Rc * np.cos(psi), zc + Rc * np.sin(psi)])
    return np.vstack([knuckle, crown])


def head_profile(
    head_type: HeadType | str,
    diameter: float,
    *,
    thickness: float = 0.0,
    depth: float | None = None,
    crown_radius: float | None = None,
    knuckle_radius: float | None = None,
    cone_half_angle: float | None = None,
    small_end_diameter: float | None = None,
    roof_slope: float = 1 / 16,
    n: int = 32,
) -> HeadProfile:
    ht = HeadType(head_type)
    R = diameter / 2.0
    if ht == HeadType.ELLIPSOIDAL_2_1:
        b = depth if depth else diameter / 4.0
        pts = _ellipse(R, b, n)
    elif ht == HeadType.HEMISPHERICAL:
        pts = _ellipse(R, depth if depth else R, n)
    elif ht in TORI_RATIOS:
        fc, fk = TORI_RATIOS[ht]
        Rc = crown_radius or fc * diameter
        rk = knuckle_radius or fk * diameter
        pts = _torispherical(R, Rc, rk, n)
    elif ht in (HeadType.CONICAL, HeadType.CONE_ROOF):
        rs = (small_end_diameter or 0.0) / 2.0
        if cone_half_angle:
            h = (R - rs) / math.tan(math.radians(cone_half_angle))
        elif depth:
            h = depth
        elif ht == HeadType.CONE_ROOF:
            h = R * roof_slope
        else:
            h = (R - rs) / math.tan(math.radians(30.0))
        pts = np.array([[R, 0.0], [rs, h]] + ([[0.0, h]] if rs > 0 else []))
    elif ht == HeadType.DOME_ROOF:
        Rc = crown_radius or diameter
        h = Rc - math.sqrt(max(Rc ** 2 - R ** 2, 0.0))
        zc = h - Rc
        t0 = math.asin(min(1.0, R / Rc))
        t = np.linspace(t0, 0.0, n)
        pts = np.column_stack([Rc * np.sin(t), zc + Rc * np.cos(t)])
        pts[0] = (R, 0.0)
    elif ht == HeadType.FLAT:
        t = thickness or max(10.0, 0.02 * diameter)
        pts = np.array([[R, 0.0], [R, t], [0.0, t]])
    elif ht == HeadType.NONE:
        pts = np.array([[R, 0.0], [0.0, 0.0]])
    else:  # pragma: no cover
        raise ValueError(ht)
    pts[-1, 0] = 0.0 if ht not in (HeadType.CONICAL, HeadType.CONE_ROOF) else pts[-1, 0]
    return HeadProfile(ht, diameter, float(pts[:, 1].max()), pts)


def standard_depth(head_type: HeadType | str, inside_diameter: float, thickness: float = 0.0) -> float:
    """Profundidad interior del fondo (sin pestaña recta)."""
    return head_profile(head_type, inside_diameter, thickness=thickness).depth


def outer_profile(head_type: HeadType | str, inside_diameter: float, thickness: float, **kw) -> HeadProfile:
    """Perfil de la superficie exterior: misma familia, diámetro exterior.

    En el elíptico 2:1 el semieje exterior es ID/4 + t (no OD/4), que es como
    se fabrica (espesor constante).
    """
    ht = HeadType(head_type)
    od = inside_diameter + 2 * thickness
    if ht == HeadType.ELLIPSOIDAL_2_1 and not kw.get("depth"):
        kw["depth"] = inside_diameter / 4.0 + thickness
    if ht == HeadType.HEMISPHERICAL and not kw.get("depth"):
        kw["depth"] = od / 2.0
    if ht in TORI_RATIOS:
        fc, fk = TORI_RATIOS[ht]
        if kw.get("crown_radius"):
            kw["crown_radius"] = kw["crown_radius"] + thickness
        if kw.get("knuckle_radius"):
            kw["knuckle_radius"] = kw["knuckle_radius"] + thickness
    return head_profile(ht, od, thickness=thickness, **kw)

"""Relaciones físicas compartidas por validadores, diff (agrupación por causa raíz)
y generador de revisiones sintéticas (propagación de cambios derivados).

Todo en mm, kg, m³ salvo que se indique.
"""
from __future__ import annotations

import math

from vellum.core.contrato import esquema as S
from vellum.core.normas.fondos import head_profile
from vellum.core.contrato.esquema import ElevationDatum, EquipmentModel, EquipmentType, HeadType, mm

WATER = 1000.0  # kg/m³


def inside_diameter(m: EquipmentModel) -> float | None:
    idia = mm(m.shell.inside_diameter)
    if idia is None and mm(m.shell.outside_diameter) is not None and mm(m.shell.thickness) is not None:
        idia = mm(m.shell.outside_diameter) - 2 * mm(m.shell.thickness)
    return idia


def outside_diameter(m: EquipmentModel) -> float | None:
    od = mm(m.shell.outside_diameter)
    if od is None and inside_diameter(m) is not None:
        od = inside_diameter(m) + 2 * (mm(m.shell.thickness) or 0.0)
    return od


def head_volume_m3(head: S.Head, inside_d: float, default: HeadType = HeadType.ELLIPSOIDAL_2_1) -> float:
    ht = head.type.value or default
    if ht in (HeadType.FLAT, HeadType.NONE):
        return 0.0
    p = head_profile(ht, inside_d, crown_radius=mm(head.crown_radius), knuckle_radius=mm(head.knuckle_radius),
                     cone_half_angle=head.cone_half_angle.si_value, small_end_diameter=mm(head.small_end_diameter))
    # la pestaña recta está dentro de la longitud TL-TL: su volumen ya lo cuenta la envolvente
    return p.volume() / 1e9


def head_depth(head: S.Head, inside_d: float, default: HeadType = HeadType.ELLIPSOIDAL_2_1) -> float:
    ht = head.type.value or default
    if ht == HeadType.NONE:
        return 0.0
    return head_profile(ht, inside_d, thickness=mm(head.thickness) or 0.0).depth  # medida desde la TL


def shell_volume_m3(m: EquipmentModel) -> float | None:
    if m.shell.sections:
        v = 0.0
        for s in m.shell.sections:
            d0, ln = mm(s.inside_diameter), mm(s.length)
            if d0 is None or ln is None:
                return None
            d1 = mm(s.inside_diameter_top) if (s.kind.value or "") == "cone" else d0
            d1 = d1 if d1 is not None else d0
            r0, r1 = d0 / 2, d1 / 2
            v += math.pi * ln * (r0 * r0 + r0 * r1 + r1 * r1) / 3
        return v / 1e9
    d, tl = inside_diameter(m), mm(m.shell.tangent_length)
    if d is None or tl is None:
        return None
    return math.pi * (d / 2) ** 2 * tl / 1e9


def capacity_m3(m: EquipmentModel) -> float | None:
    """Volumen interior total (envolvente + fondos)."""
    vs = shell_volume_m3(m)
    if vs is None:
        return None
    if m.etype in (EquipmentType.PUMP, EquipmentType.COMPRESSOR):
        return None
    d_bot = mm(m.shell.sections[0].inside_diameter) if m.shell.sections else inside_diameter(m)
    d_top = (mm(m.shell.sections[-1].inside_diameter_top) or mm(m.shell.sections[-1].inside_diameter)) \
        if m.shell.sections else inside_diameter(m)
    tank = m.etype == EquipmentType.STORAGE_TANK
    vb = head_volume_m3(m.bottom_head, d_bot, HeadType.FLAT if tank else HeadType.ELLIPSOIDAL_2_1)
    vt = 0.0 if tank else head_volume_m3(m.top_head, d_top)
    return vs + vb + vt


def steel_weight_kg(m: EquipmentModel) -> float | None:
    """Peso aproximado de envolvente + fondos (sin boquillas ni internos)."""
    from vellum.core.normas.materiales import steel_density

    d, t = inside_diameter(m), mm(m.shell.thickness)
    if d is None or t is None:
        return None
    rho = steel_density(m.design.material_shell.value)
    tl = mm(m.shell.tangent_length) or sum(mm(s.length) or 0 for s in m.shell.sections)
    shell = math.pi * (d + t) * t * tl / 1e9
    heads = 0.0
    for h in (m.bottom_head, m.top_head):
        th = mm(h.thickness) or t
        # área aproximada del fondo 2:1 ≈ 1,09 · D²
        heads += 1.09 * (d + th) ** 2 * th / 1e9
    return (shell + heads) * rho


def elevations_follow_support(m: EquipmentModel) -> bool:
    """¿Cambia la elevación de las boquillas si cambia el faldón/patas/silletas?

    Sí si las elevaciones se miden desde la base o desde la cota de planta.
    No si se miden desde la línea de tangencia.
    """
    d = m.conventions.elevation_datum.value
    return d in (ElevationDatum.BASE, ElevationDatum.GRADE)


def support_height(m: EquipmentModel) -> float | None:
    sup = m.support
    if sup.skirt is not None and mm(sup.skirt.height) is not None:
        return mm(sup.skirt.height)
    if sup.legs is not None and mm(sup.legs.height) is not None:
        return mm(sup.legs.height)
    if sup.saddles is not None and mm(sup.saddles.axis_height) is not None:
        return mm(sup.saddles.axis_height)
    return None


def is_vertical(m: EquipmentModel) -> bool:
    return m.etype in (EquipmentType.VERTICAL_VESSEL, EquipmentType.COLUMN, EquipmentType.STORAGE_TANK)


def nozzle_absolute_elevation(m: EquipmentModel, n: S.Nozzle) -> float | None:
    """Elevación respecto a la TL inferior (independiente del datum)."""
    e = mm(n.elevation)
    if e is None:
        return None
    d = m.conventions.elevation_datum.value
    if d == ElevationDatum.BTL or not is_vertical(m):
        return e
    sh = support_height(m) or 0.0
    if d == ElevationDatum.GRADE:
        return e - (mm(m.conventions.datum_elevation) or 0.0) - sh
    return e - sh

"""Familia 1 · Recipiente vertical, columna y tanque de almacenamiento: envolvente (con tramos y conos de transición),
fondos, faldón + anillo base, patas o fondo plano, y sus boquillas (en virola o en fondos).

Sistema de coordenadas del equipo (mm): Z arriba, Y = norte de planta, X = este; aquí z = 0 en la TL inferior (BTL).
``build_assembly`` lo desplaza luego al origen pedido.

Viene de hack-tc03: ``ga2model/geometry/families.py`` (bloque «Recipientes verticales, columnas y tanques»).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from vellum.core.contrato import esquema as S
from vellum.core.contrato.esquema import (EquipmentModel, EquipmentType, HeadType, NozzleDirection, NozzleLocation,
                                          ProjectionReference, SupportType, mm)
from vellum.core.normas import bridas as FL
from vellum.core.normas import tuberia as PIPE
from vellum.core.normas.fondos import HeadProfile, outer_profile

from .boquillas import (_connected_tag, _default_projection, _flow, _head_radius_at, _head_z_at, _resolve_nozzle_nps,
                        _safe_pipe_od, _safe_wall_thickness, _unique_nozzle_marks, _unit, nozzle_solids)
from .piezas import Assumption, Component, Port, _Ctx
from .primitivas import Cylinder, Revolved, Solid, frustum, translate


@dataclass
class _Section:
    kind: str
    r0: float  # radio exterior inferior
    r1: float  # radio exterior superior
    t: float
    z0: float
    z1: float


def _vertical(model: EquipmentModel, ctx: _Ctx) -> tuple[list[Component], float, dict]:
    sh = model.shell
    is_tank = model.etype == EquipmentType.STORAGE_TANK
    t = ctx.get(sh.thickness, "shell.thickness", None, "")
    idia = ctx.get(sh.inside_diameter, "shell.inside_diameter", None, "")
    odia = ctx.get(sh.outside_diameter, "shell.outside_diameter", None, "")
    if t is None:
        base_d = idia or odia or 2000.0
        t = ctx.get(None, "shell.thickness", max(6.0, round(base_d / 200.0)), "espesor por defecto D/200")
    t = max(float(t), 2.0)
    if idia is None and odia is not None:
        idia = float(odia) - 2 * t
    if idia is None:
        idia = ctx.get(None, "shell.inside_diameter", 2000.0, "diámetro no leído")
    idia = max(float(idia), 50.0)
    odia = idia + 2 * t

    sections: list[_Section] = []
    z = 0.0
    if sh.sections:
        for i, sec in enumerate(sh.sections):
            st = max(float(ctx.get(sec.thickness, f"shell.sections[{i}].thickness", t, "espesor del tramo = envolvente")), 2.0)
            sid = max(float(ctx.get(sec.inside_diameter, f"shell.sections[{i}].inside_diameter", idia, "tramo sin diámetro")), 50.0)
            sl = max(float(ctx.get(sec.length, f"shell.sections[{i}].length", 1000.0, "tramo sin longitud")), 10.0)
            kind = (sec.kind.value or "cylinder").lower()
            sid1 = max(float(ctx.get(sec.inside_diameter_top, f"shell.sections[{i}].inside_diameter_top", sid,
                                     "cono sin diámetro superior")), 50.0) if kind == "cone" else sid
            sections.append(_Section(kind, sid / 2 + st, sid1 / 2 + st, st, z, z + sl))
            z += sl
        tl = z
        given_tl = mm(sh.tangent_length)
        if given_tl and abs(given_tl - tl) > 5:
            ctx.warnings.append(f"TL-TL {given_tl:.0f} mm ≠ suma de tramos {tl:.0f} mm; se usa la suma")
    else:
        tl = max(float(ctx.get(sh.tangent_length, "shell.tangent_length", 3.0 * idia, "TL-TL no leída (3·D)")), 50.0)
        sections.append(_Section("cylinder", odia / 2, odia / 2, t, 0.0, tl))

    comps: list[Component] = []
    for i, s in enumerate(sections):
        key = "SHELL" if len(sections) == 1 else (f"CONE:{i + 1}" if s.kind == "cone" else f"SHELL:{i + 1}")
        if s.kind == "cone":
            solid: Solid = frustum(s.r0, s.r1, s.z1 - s.z0, translate(0, 0, s.z0))
        else:
            solid = Cylinder(placement=translate(0, 0, s.z0), radius=s.r0, height=s.z1 - s.z0)
        paths = ["shell.inside_diameter", "shell.thickness", "shell.tangent_length", "shell.outside_diameter"] \
            if len(sections) == 1 else [f"shell.sections[{i}].{f}" for f in ("inside_diameter", "thickness", "length")]
        comps.append(Component(key, "cone" if s.kind == "cone" else "shell",
                               "Envolvente" if s.kind != "cone" else "Transición cónica", [solid], paths,
                               {"OutsideDiameter_mm": round(2 * s.r0, 1), "Length_mm": round(s.z1 - s.z0, 1),
                                "Thickness_mm": s.t}))

    heads: dict[str, HeadProfile] = {}
    for pos, head, r_out, t_def in (("bottom", model.bottom_head, sections[0].r0, sections[0].t),
                                    ("top", model.top_head, sections[-1].r1, sections[-1].t)):
        default_type = (HeadType.FLAT if pos == "bottom" else HeadType.CONE_ROOF) if is_tank else HeadType.ELLIPSOIDAL_2_1
        htype = head.type.value
        if htype is None:
            ctx.assumptions.append(Assumption(f"{pos}_head.type", default_type.value, "tipo de fondo no leído"))
            htype = default_type
        ht = ctx.get(head.thickness, f"{pos}_head.thickness", t_def, "espesor del fondo = envolvente")
        inner_d = 2 * (r_out - t_def)
        prof = outer_profile(htype, inner_d, ht, crown_radius=mm(head.crown_radius),
                             knuckle_radius=mm(head.knuckle_radius),
                             cone_half_angle=head.cone_half_angle.si_value,
                             small_end_diameter=mm(head.small_end_diameter))
        # La pestaña recta queda entre la TL y la soldadura con la envolvente: forma parte de la longitud
        # TL-TL y la modela la envolvente (confirmado con el IFC de KX-C-0003). El fondo empieza en la TL.
        sf = 0.0
        pts = prof.points.copy()
        if pos == "bottom":
            pts[:, 1] = -pts[:, 1]
            placement = np.eye(4)
        else:
            placement = translate(0, 0, tl)
        heads[pos] = HeadProfile(prof.type, prof.diameter, prof.depth + sf, pts if pos == "top" else
                                 np.column_stack([pts[:, 0], -pts[:, 1]]))
        comps.append(Component(f"HEAD:{pos.upper()}", "head",
                               f"Fondo {'inferior' if pos == 'bottom' else 'superior'} ({HeadType(htype).value})",
                               [Revolved(placement=placement, profile=pts)],
                               [f"{pos}_head.type", f"{pos}_head.thickness"],
                               {"HeadType": HeadType(htype).value, "Depth_mm": round(prof.depth + sf, 1),
                                "Thickness_mm": ht}))

    # Soporte
    sup = model.support
    stype = sup.type.value or (SupportType.FLAT_BOTTOM if is_tank else SupportType.SKIRT)
    if sup.type.value is None:
        ctx.assumptions.append(Assumption("support.type", stype.value, "tipo de soporte no leído"))
    base_z = -heads["bottom"].depth
    od0 = 2 * sections[0].r0
    if stype == SupportType.SKIRT:
        sk = sup.skirt or S.Skirt()
        h = float(ctx.get(sk.height, "support.skirt.height", max(1000.0, round(0.6 * od0, -2)), "altura de faldón"))
        sod = max(float(ctx.get(sk.outside_diameter, "support.skirt.outside_diameter", od0, "faldón = OD envolvente")), 50.0)
        st = float(ctx.get(sk.thickness, "support.skirt.thickness", max(8.0, round(od0 / 250)), "espesor de faldón"))
        st = max(2.0, min(st, sod * 0.2))
        bod = max(float(ctx.get(sk.base_ring_od, "support.skirt.base_ring_od", sod + 300.0, "anillo base OD")), sod)
        bid = float(ctx.get(sk.base_ring_id, "support.skirt.base_ring_id", sod - 2 * st - 200.0, "anillo base ID"))
        bid = max(0.0, min(bid, bod - 10.0))
        bt = float(ctx.get(sk.base_ring_thickness, "support.skirt.base_ring_thickness", 25.0, "espesor anillo base"))
        bt = max(2.0, min(bt, max(h * 0.45, 2.0)))
        if h < bt + 50.0:
            ctx.warnings.append(f"Altura de faldón {h:.0f} mm <= espesor anillo base {bt:.0f} mm; ajustada a {bt + 50.0:.0f} mm")
            h = bt + 50.0
        base_z = -h
        comps.append(Component("SKIRT", "skirt", "Faldón",
                               [Cylinder(placement=translate(0, 0, -h + bt), radius=sod / 2, height=h - bt,
                                         inner_radius=sod / 2 - st)],
                               ["support.skirt.height", "support.skirt.outside_diameter", "support.skirt.thickness"],
                               {"Height_mm": h, "OutsideDiameter_mm": sod, "Thickness_mm": st}))
        comps.append(Component("BASE_RING", "base_ring", "Anillo base",
                               [Cylinder(placement=translate(0, 0, -h), radius=bod / 2, height=bt,
                                         inner_radius=bid / 2)],
                               ["support.skirt.base_ring_od", "support.skirt.base_ring_id",
                                "support.skirt.base_ring_thickness"],
                               {"OutsideDiameter_mm": bod, "InsideDiameter_mm": bid, "Thickness_mm": bt}))
    elif stype == SupportType.LEGS:
        lg = sup.legs or S.Legs()
        n = int(lg.count.value or 0) or 4
        if not lg.count.value:
            ctx.assumptions.append(Assumption("support.legs.count", n, "número de patas"))
        h = ctx.get(lg.height, "support.legs.height", max(600.0, round(0.4 * od0, -2)), "altura de patas")
        size = ctx.get(lg.size, "support.legs.size", float(PIPE.pipe_od(6 if od0 < 1500 else 8)), "perfil de pata")
        circ = ctx.get(lg.circle_diameter, "support.legs.circle_diameter", od0 + size * 0.2, "círculo de patas")
        a0 = lg.start_orientation.si_value or 45.0
        top = max(300.0, 0.2 * od0)
        base_z = -h
        for i in range(n):
            az = math.radians(a0 + 360.0 * i / n)
            x, y = circ / 2 * math.sin(az), circ / 2 * math.cos(az)
            comps.append(Component(f"LEG:{i + 1}", "leg", f"Pata {i + 1}",
                                   [Cylinder(placement=translate(x, y, -h), radius=size / 2, height=h + top)],
                                   ["support.legs.height", "support.legs.size", "support.legs.count"],
                                   {"Height_mm": h, "Size_mm": size}))
    elif stype == SupportType.FLAT_BOTTOM:
        base_z = -heads["bottom"].depth
    return comps, base_z, {"heads": heads, "sections": sections, "tl": tl, "t": t}


def _radius_at(sections: list[_Section], z: float) -> float:
    for s in sections:
        if s.z0 - 1e-6 <= z <= s.z1 + 1e-6:
            if s.z1 == s.z0:
                return s.r0
            return s.r0 + (s.r1 - s.r0) * (z - s.z0) / (s.z1 - s.z0)
    return sections[0].r0 if z < 0 else sections[-1].r1


def _azimuth(model: EquipmentModel, theta: float) -> float:
    c = model.conventions
    z0 = c.orientation_zero.si_value or 0.0
    cw = c.orientation_clockwise.value
    cw = True if cw is None else bool(cw)
    return math.radians(z0 + (theta if cw else -theta))


def _vertical_nozzles(model: EquipmentModel, ctx: _Ctx, geo: dict, offset: float) -> list[Component]:
    comps = []
    sections: list[_Section] = geo["sections"]
    heads: dict[str, HeadProfile] = geo["heads"]
    tl: float = geo["tl"]
    conv = model.conventions
    proj_ref = conv.projection_reference.value or ProjectionReference.AXIS
    head_ref = conv.head_projection_reference.value or ProjectionReference.TANGENT_LINE
    for n, mark in _unique_nozzle_marks(model.nozzles, ctx):
        p = f"nozzles[{mark}]"
        before = len(ctx.assumptions)
        nps, nps_reason = _resolve_nozzle_nps(n)
        if nps is None:
            nps = 2.0
            ctx.assumptions.append(Assumption(f"{p}.size", nps, "tamaño no leído o no estándar"))
        elif nps_reason:
            ctx.assumptions.append(Assumption(f"{p}.size", nps, nps_reason))
        rating, rat_reason = FL.resolve_rating(
            int(n.rating.value) if n.rating.value is not None else None,
            n.flange_type.value,
        )
        if rating is None:
            rating = 150
            ctx.assumptions.append(Assumption(f"{p}.rating", rating, "clase no leída o no estándar"))
        elif rat_reason:
            ctx.assumptions.append(Assumption(f"{p}.rating", rating, rat_reason))
        loc = n.location.value or NozzleLocation.SHELL
        theta = ctx.angle(n.orientation, f"{p}.orientation", 0.0, "orientación no leída")
        az = _azimuth(model, theta)
        radial = np.array([math.sin(az), math.cos(az), 0.0])
        proj = mm(n.projection)
        elev = mm(n.elevation)
        dirn = n.direction.value
        drop_solid: Solid | None = None
        if loc in (NozzleLocation.SHELL, NozzleLocation.CASING) or dirn == NozzleDirection.RADIAL:
            if elev is None:
                elev = offset + tl / 2
                ctx.assumptions.append(Assumption(f"{p}.elevation", elev, "elevación no leída"))
            zb = elev - offset
            R = _radius_at(sections, zb)
            if zb > tl and loc != NozzleLocation.SHELL:
                R = max(1.0, _head_radius_at(heads["top"], zb - tl))
            if zb < 0 and loc != NozzleLocation.SHELL:
                R = max(1.0, _head_radius_at(heads["bottom"], -zb))
            if proj is None:
                proj = _default_projection(nps, rating) + (R if proj_ref == ProjectionReference.AXIS else 0.0)
                ctx.assumptions.append(Assumption(f"{p}.projection", proj, "proyección estándar"))
            dist = proj if proj_ref == ProjectionReference.AXIS else R + proj
            center = np.array([0.0, 0.0, zb])
            lateral = mm(n.radial_offset) or 0.0
            side = np.array([math.cos(az), -math.sin(az), 0.0])
            d = radial
            if dirn == NozzleDirection.CUSTOM and n.direction_vector:
                d = _unit(n.direction_vector, fallback=tuple(radial))
            face = center + side * lateral + d * dist
            if loc == NozzleLocation.BOTTOM_HEAD and dirn == NozzleDirection.RADIAL and zb < -heads["bottom"].depth:
                od_drop = max(float(mm(n.neck_outside_diameter) or _safe_pipe_od(nps)), 12.0)
                wt_drop = max(1.5, min(_safe_wall_thickness(nps, n.schedule.value), od_drop * 0.35))
                rid_drop = max(od_drop / 2 - wt_drop, od_drop / 2 * 0.6)
                elbow_xy = side * lateral
                z_head = -heads["bottom"].depth + 20.0
                if z_head - zb > 1.0:
                    drop_solid = Cylinder(
                        placement=translate(float(elbow_xy[0]), float(elbow_xy[1]), float(zb)),
                        radius=od_drop / 2,
                        height=float(z_head - zb),
                        inner_radius=rid_drop,
                    )
                start = center + side * lateral
            else:
                start = center + side * lateral + d * max(R - geo["t"] - 5.0, 0.0)
        else:
            top = loc in (NozzleLocation.TOP_HEAD, NozzleLocation.ROOF)
            hp = heads["top" if top else "bottom"]
            ro = mm(n.radial_offset) or 0.0
            sgn = 1.0 if top else -1.0
            surf = (tl + _head_z_at(hp, ro)) if top else -_head_z_at(hp, ro)
            if dirn in (NozzleDirection.UP, NozzleDirection.DOWN):
                sgn = 1.0 if dirn == NozzleDirection.UP else -1.0
            d = np.array([0.0, 0.0, sgn])
            if dirn == NozzleDirection.CUSTOM and n.direction_vector:
                d = _unit(n.direction_vector, fallback=(0.0, 0.0, sgn))
            if elev is not None:
                zf = elev - offset
            elif proj is not None:
                if head_ref == ProjectionReference.HEAD_APEX:
                    zf = (tl + hp.depth + proj) if top else (-hp.depth - proj)
                else:
                    zf = (tl + proj) if top else (-proj)
            else:
                zf = surf + sgn * _default_projection(nps, rating)
                ctx.assumptions.append(Assumption(f"{p}.projection", zf, "proyección estándar desde el fondo"))
            xy = radial * ro
            face = np.array([xy[0], xy[1], zf])
            start = np.array([xy[0], xy[1], surf - sgn * 30.0])
        solids, props = nozzle_solids(face, d, start, nps, rating, n.schedule.value,
                                      mm(n.neck_outside_diameter), n.flange_type.value)
        if drop_solid is not None:
            solids = [drop_solid] + solids
        props.update({"Mark": mark, "NPS": float(nps), "Rating": int(rating), "Service": n.service.value or "",
                      "Facing": n.facing.value or "RF", "Location": (loc.value if loc else "shell"),
                      "FaceX_mm": round(float(face[0]), 1), "FaceY_mm": round(float(face[1]), 1),
                      "FaceZ_mm": round(float(face[2] + offset), 1), "Orientation_deg": theta})
        port = Port(
            mark, face, d, nps, rating, _flow(n.service.value),
            facing=n.facing.value or "RF",
            schedule=n.schedule.value,
            service=n.service.value,
            flange_type=n.flange_type.value,
            connected_tag=_connected_tag(n.service.value, model.tag_value),
        )
        comp = Component(f"NOZZLE:{mark}", "nozzle", f"Boquilla {mark}", solids,
                         [f"{p}.{f}" for f in ("size", "rating", "elevation", "orientation", "projection", "service")],
                         props, port,
                         ctx.assumptions[before:])
        comps.append(comp)
    return comps

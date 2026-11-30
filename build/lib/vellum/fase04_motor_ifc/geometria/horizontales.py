"""Familia 2 · Recipiente horizontal e intercambiador de carcasa: envolvente, fondos, silletas y boquillas.

Sistema «BTL» de la familia: x a lo largo del eje desde la TL de referencia, z = 0 en el eje.

Viene de hack-tc03: ``ga2model/geometry/families.py`` (bloque «Horizontales»).
"""
from __future__ import annotations

import math

import numpy as np

from vellum.core.contrato import esquema as S
from vellum.core.contrato.esquema import EquipmentModel, HeadType, NozzleLocation, ProjectionReference, mm
from vellum.core.normas import bridas as FL
from vellum.core.normas.fondos import outer_profile

from .boquillas import (_connected_tag, _default_projection, _flow, _head_z_at, _resolve_nozzle_nps,
                        _unique_nozzle_marks, nozzle_solids)
from .piezas import Assumption, Component, Port, _Ctx
from .primitivas import Cylinder, Extrusion, Revolved, frame


def _horizontal(model: EquipmentModel, ctx: _Ctx) -> tuple[list[Component], float, dict]:
    sh = model.shell
    t = ctx.get(sh.thickness, "shell.thickness", None, "")
    idia = ctx.get(sh.inside_diameter, "shell.inside_diameter", None, "")
    odia = ctx.get(sh.outside_diameter, "shell.outside_diameter", None, "")
    if t is None:
        t = ctx.get(None, "shell.thickness", max(6.0, round((idia or odia or 2000) / 200.0)), "espesor D/200")
    t = max(float(t), 2.0)
    if idia is None:
        idia = (float(odia) - 2 * t) if odia else ctx.get(None, "shell.inside_diameter", 2000.0, "diámetro no leído")
    idia = max(float(idia), 50.0)
    od = idia + 2 * t
    tl = max(float(ctx.get(sh.tangent_length, "shell.tangent_length", 3.0 * idia, "TL-TL no leída (3·D)")), 50.0)
    sd = model.support.saddles or S.Saddles()
    axis_h = max(float(ctx.get(sd.axis_height, "support.saddles.axis_height", od / 2 + 600.0, "altura del eje")),
                 od / 2 + 50.0)
    # sistema "BTL": x a lo largo del eje desde la TL de referencia, z = 0 en el eje
    ax = np.array([1.0, 0.0, 0.0])
    comps = [Component("SHELL", "shell", "Envolvente",
                       [Cylinder(placement=frame((0, 0, 0), ax, (0, 0, 1)), radius=od / 2, height=tl)],
                       ["shell.inside_diameter", "shell.thickness", "shell.tangent_length"],
                       {"OutsideDiameter_mm": od, "Length_mm": tl, "Thickness_mm": t})]
    heads = {}
    for pos, head, x0, d in (("bottom", model.bottom_head, 0.0, -1.0), ("top", model.top_head, tl, 1.0)):
        htype = head.type.value
        if htype is None:
            htype = HeadType.ELLIPSOIDAL_2_1
            ctx.assumptions.append(Assumption(f"{pos}_head.type", htype.value, "tipo de fondo no leído"))
        ht = ctx.get(head.thickness, f"{pos}_head.thickness", t, "espesor del fondo = envolvente")
        prof = outer_profile(htype, idia, ht, crown_radius=mm(head.crown_radius),
                             knuckle_radius=mm(head.knuckle_radius), cone_half_angle=head.cone_half_angle.si_value)
        heads[pos] = prof
        comps.append(Component(f"HEAD:{pos.upper()}", "head",
                               f"Fondo {'de referencia' if pos == 'bottom' else 'opuesto'} ({HeadType(htype).value})",
                               [Revolved(placement=frame((x0, 0, 0), d * ax, (0, 0, 1)), profile=prof.points)],
                               [f"{pos}_head.type", f"{pos}_head.thickness"],
                               {"HeadType": HeadType(htype).value, "Depth_mm": round(prof.depth, 1)}))
    count = int(sd.count.value or 2)
    positions = [mm(p) for p in sd.positions if mm(p) is not None]
    if len(positions) != count:
        positions = [0.2 * tl, 0.8 * tl] if count == 2 else list(np.linspace(0.15 * tl, 0.85 * tl, count))
        ctx.assumptions.append(Assumption("support.saddles.positions", positions, "posiciones típicas (0,2·L)"))
    width = max(float(ctx.get(sd.width, "support.saddles.width", 250.0, "ancho de silleta")), 20.0)
    blen = max(float(ctx.get(sd.base_length, "support.saddles.base_length", round(0.85 * od, -1), "base de silleta")), 50.0)
    contact = sd.contact_angle.si_value or 120.0
    R = od / 2
    half = math.radians(contact / 2)
    arc_t = np.linspace(-half, half, 17)
    arc = np.column_stack([R * np.sin(arc_t), -R * np.cos(arc_t)])  # (y, z) relativo al eje
    for i, xs in enumerate(positions):
        # orden: base izquierda -> base derecha -> arco de derecha a izquierda
        poly = np.vstack([[-blen / 2, -axis_h], [blen / 2, -axis_h], arc[np.argsort(-arc[:, 0])]])
        placement = frame((xs - width / 2, 0, 0), (1, 0, 0), (0, 1, 0))
        comps.append(Component(f"SADDLE:{i + 1}", "saddle", f"Silleta {i + 1}",
                               [Extrusion(placement=placement, polygon=poly, depth=width)],
                               ["support.saddles.positions", "support.saddles.axis_height", "support.saddles.width"],
                               {"Station_mm": xs, "Width_mm": width, "BaseLength_mm": blen}))
    return comps, -axis_h, {"heads": heads, "tl": tl, "od": od, "t": t}


def _horizontal_nozzles(model: EquipmentModel, ctx: _Ctx, geo: dict) -> list[Component]:
    comps = []
    tl, od, t = geo["tl"], geo["od"], geo["t"]
    R = od / 2
    proj_ref = model.conventions.projection_reference.value or ProjectionReference.AXIS
    cw = model.conventions.orientation_clockwise.value
    sign = -1.0 if cw is False else 1.0
    for n, mark in _unique_nozzle_marks(model.nozzles, ctx):
        p = f"nozzles[{mark}]"
        before = len(ctx.assumptions)
        nps, nps_reason = _resolve_nozzle_nps(n)
        if nps is None:
            nps = 2.0
            ctx.assumptions.append(Assumption(f"{p}.size", nps, "tamaño no leído"))
        elif nps_reason:
            ctx.assumptions.append(Assumption(f"{p}.size", nps, nps_reason))
        rating, rat_reason = FL.resolve_rating(
            int(n.rating.value) if n.rating.value is not None else None,
            n.flange_type.value,
        )
        if rating is None:
            rating = 150
            ctx.assumptions.append(Assumption(f"{p}.rating", rating, "clase no leída"))
        elif rat_reason:
            ctx.assumptions.append(Assumption(f"{p}.rating", rating, rat_reason))
        theta = math.radians(ctx.angle(n.orientation, f"{p}.orientation", 0.0, "orientación no leída"))
        radial = np.array([0.0, sign * math.sin(theta), math.cos(theta)])  # 0° = arriba
        loc = n.location.value or NozzleLocation.SHELL
        proj = mm(n.projection)
        if loc == NozzleLocation.SHELL:
            xs = mm(n.elevation)
            if xs is None:
                xs = tl / 2
                ctx.assumptions.append(Assumption(f"{p}.elevation", xs, "estación no leída"))
            if proj is None:
                proj = _default_projection(nps, rating) + (R if proj_ref == ProjectionReference.AXIS else 0)
                ctx.assumptions.append(Assumption(f"{p}.projection", proj, "proyección estándar"))
            dist = proj if proj_ref == ProjectionReference.AXIS else R + proj
            d = radial
            lateral = mm(n.radial_offset) or 0.0
            side = np.array([0.0, math.cos(theta), -sign * math.sin(theta)])
            face = np.array([xs, 0, 0]) + side * lateral + d * dist
            start = np.array([xs, 0, 0]) + side * lateral + d * (R - t - 5)
        else:
            top = loc == NozzleLocation.TOP_HEAD
            hp = geo["heads"]["top" if top else "bottom"]
            ro = mm(n.radial_offset) or 0.0
            d = np.array([1.0 if top else -1.0, 0, 0])
            surf = _head_z_at(hp, ro)
            off = radial * ro
            if proj is None:
                proj = surf + _default_projection(nps, rating)
                ctx.assumptions.append(Assumption(f"{p}.projection", proj, "proyección estándar"))
            xf = tl + proj if top else -proj
            face = np.array([xf, off[1], off[2]])
            start = np.array([tl + surf - 30 if top else -surf + 30, off[1], off[2]])
        solids, props = nozzle_solids(face, d, start, nps, rating, n.schedule.value,
                                      mm(n.neck_outside_diameter), n.flange_type.value)
        props.update({"Mark": mark, "NPS": float(nps), "Rating": int(rating), "Service": n.service.value or ""})
        port = Port(
            mark, face, d, nps, rating, _flow(n.service.value),
            facing=n.facing.value or "RF",
            schedule=n.schedule.value,
            service=n.service.value,
            flange_type=n.flange_type.value,
            connected_tag=_connected_tag(n.service.value, model.tag_value),
        )
        comps.append(Component(f"NOZZLE:{mark}", "nozzle", f"Boquilla {mark}", solids,
                               [f"{p}.{f}" for f in ("size", "rating", "elevation", "orientation", "projection")],
                               props, port,
                               ctx.assumptions[before:]))
    return comps

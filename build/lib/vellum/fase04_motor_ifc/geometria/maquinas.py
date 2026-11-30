"""Familia 3 · Bomba y compresor (bancada, carcasa, acoplamiento, motor y pedestales, en envolvente simplificada) y
la plantilla de reserva ``generic_box`` para perfiles sin cuerpo conocido.

Viene de hack-tc03: ``ga2model/geometry/families.py`` (bloque «Máquinas» y ``_generic_box``).
"""
from __future__ import annotations

import math

import numpy as np

from vellum.core.contrato import esquema as S
from vellum.core.contrato.esquema import EquipmentModel, NozzleDirection, mm
from vellum.core.normas import bridas as FL

from .boquillas import _connected_tag, _flow, _resolve_nozzle_nps, _unique_nozzle_marks, _unit, nozzle_solids
from .piezas import Assumption, Component, Port, _Ctx
from .primitivas import Cylinder, box, frame, translate


def _machine(model: EquipmentModel, ctx: _Ctx) -> tuple[list[Component], float, dict]:
    pk = model.package or S.Package()
    L = ctx.get(pk.baseplate_length, "package.baseplate_length", 1800.0, "bancada por defecto")
    W = ctx.get(pk.baseplate_width, "package.baseplate_width", 700.0, "bancada por defecto")
    H = ctx.get(pk.baseplate_height, "package.baseplate_height", 200.0, "bancada por defecto")
    cd = ctx.get(pk.casing_diameter, "package.casing_diameter", 500.0, "carcasa por defecto")
    cl = ctx.get(pk.casing_length, "package.casing_length", 600.0, "carcasa por defecto")
    dd = ctx.get(pk.driver_diameter, "package.driver_diameter", 450.0, "motor por defecto")
    dl = ctx.get(pk.driver_length, "package.driver_length", 800.0, "motor por defecto")
    kl = ctx.get(pk.coupling_length, "package.coupling_length", 200.0, "acoplamiento por defecto")
    shaft = ctx.get(pk.shaft_height, "package.shaft_height", H + max(cd, dd) / 2 + 100.0, "altura de eje")
    x0 = 0.08 * L
    ax = (1.0, 0.0, 0.0)
    comps = [Component("BASEPLATE", "baseplate", "Bancada", [box(L, W, H, translate(L / 2, 0, 0))],
                       ["package.baseplate_length", "package.baseplate_width", "package.baseplate_height"],
                       {"Length_mm": L, "Width_mm": W, "Height_mm": H})]
    parts = (("CASING", "casing", "Carcasa", cd, cl, x0),
             ("COUPLING", "coupling", "Acoplamiento", min(cd, dd) * 0.35, kl, x0 + cl),
             ("DRIVER", "driver", "Accionamiento", dd, dl, x0 + cl + kl))
    for key, kind, name, dia, ln, xs in parts:
        comps.append(Component(key, kind, name, [Cylinder(placement=frame((xs, 0, shaft), ax, (0, 0, 1)),
                                                          radius=dia / 2, height=ln)],
                               [f"package.{kind}_diameter", f"package.{kind}_length"],
                               {"Diameter_mm": dia, "Length_mm": ln}))
        if kind != "coupling" and shaft - dia / 2 > H:
            ph = shaft - dia / 2 - H + dia * 0.1
            comps.append(Component(f"PEDESTAL:{key}", "pedestal", f"Soporte {name.lower()}",
                                   [box(ln * 0.5, dia * 0.6, ph, translate(xs + ln / 2, 0, H))], [], {}))
    nozzles = []
    for n, mark in _unique_nozzle_marks(model.nozzles, ctx):
        p = f"nozzles[{mark}]"
        before = len(ctx.assumptions)
        nps, nps_reason = _resolve_nozzle_nps(n)
        if nps is None:
            nps = 4.0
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
        px = ctx.get(n.position_x, f"{p}.position_x", x0 + cl / 2, "posición X = centro de carcasa")
        py = ctx.get(n.position_y, f"{p}.position_y", 0.0, "posición Y = eje")
        dirn = n.direction.value or NozzleDirection.UP
        if dirn == NozzleDirection.CUSTOM and n.direction_vector:
            d = _unit(n.direction_vector, fallback=(0.0, 0.0, 1.0))
        elif dirn == NozzleDirection.DOWN:
            d = np.array([0.0, 0.0, -1.0])
        elif dirn == NozzleDirection.RADIAL:
            th = math.radians(n.orientation.si_value or 0.0)
            d = np.array([math.sin(th), math.cos(th), 0.0])
        else:
            d = np.array([0.0, 0.0, 1.0])
        elev = mm(n.elevation)
        center = np.array([px, py, shaft])
        if elev is not None and abs(d[2]) > 0.5:
            face = np.array([px, py, elev])
        else:
            pr = ctx.get(n.projection, f"{p}.projection", cd / 2 + 150.0, "proyección desde el eje")
            face = center + d * pr
        start = center + d * (cd / 4)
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
        nozzles.append(Component(f"NOZZLE:{mark}", "nozzle", f"Boquilla {mark}", solids,
                                 [f"{p}.{f}" for f in ("size", "rating", "elevation", "position_x", "position_y")],
                                 props, port,
                                 ctx.assumptions[before:]))
    return comps + nozzles, 0.0, {}


def _generic_box(model: EquipmentModel, ctx: _Ctx) -> tuple[list[Component], float, dict]:
    """Plantilla de reserva ``generic_box`` para perfiles desconocidos (GENERIC / TURBINE sin cuerpo)."""
    pk = model.package or S.Package()
    sh = model.shell
    d_fallback = mm(sh.outside_diameter) or mm(sh.inside_diameter) or 1500.0
    L = max(float(ctx.get(pk.baseplate_length, "package.baseplate_length", max(d_fallback, 2000.0), "longitud caja genérica")), 100.0)
    W = max(float(ctx.get(pk.baseplate_width, "package.baseplate_width", max(d_fallback, 1500.0), "ancho caja genérica")), 100.0)
    H = max(float(ctx.get(pk.baseplate_height, "package.baseplate_height", mm(sh.tangent_length) or 2000.0, "altura caja genérica")), 100.0)
    ctx.warnings.append("Plantilla de reserva generic_box aplicada")
    comps: list[Component] = [
        Component(
            "ENVELOPE",
            "envelope",
            "Envolvente genérica",
            [box(L, W, H, translate(0.0, 0.0, 0.0))],
            ["package.baseplate_length", "package.baseplate_width", "package.baseplate_height"],
            {"Length_mm": L, "Width_mm": W, "Height_mm": H},
        )
    ]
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
        th = math.radians(ctx.angle(n.orientation, f"{p}.orientation", 0.0, "orientación por defecto"))
        d = _unit(n.direction_vector, fallback=(math.sin(th), math.cos(th), 0.0)) if (
            n.direction.value == NozzleDirection.CUSTOM and n.direction_vector
        ) else np.array([math.sin(th), math.cos(th), 0.0])
        px = mm(n.position_x)
        py = mm(n.position_y)
        pz = mm(n.elevation)
        if px is not None and py is not None:
            face = np.array([px, py, pz if pz is not None else H / 2])
            start = np.array([0.0, 0.0, face[2]])
        else:
            pr = ctx.get(n.projection, f"{p}.projection", max(L, W) / 2 + 200.0, "proyección genérica")
            z_pos = pz if pz is not None else H / 2
            face = np.array([0.0, 0.0, z_pos]) + d * pr
            start = np.array([0.0, 0.0, z_pos])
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
                               props, port, ctx.assumptions[before:]))
    return comps, 0.0, {}

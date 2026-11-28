"""Boquillas y bridas: tablas públicas (grado B), clase mínima por P–T (C) y reglas de proyecto."""
from __future__ import annotations

import math

from vellum.core.contrato.esquema import mm
from vellum.core.normas import bridas as FL
from vellum.core.normas import tuberia as PIPE
from vellum.fase03_inferencia.reglas.base import Derived, Grade, Proposal, RuleSpec, Scope
from vellum.fase03_inferencia.reglas.registro import rule
from vellum.fase03_inferencia.reglas.catalogo._util import fmt, nozzle_nps

PUB = Scope.PUBLIC
IN = 25.4
# hilos por pulgada de los espárragos de brida (UNC hasta 7/8″, serie 8UN desde 1″)
_TPI = {0.5: 13, 0.625: 11, 0.75: 10, 0.875: 9}


def _p(n, f: str) -> str:
    return f"nozzles[{n.key}].{f}"


@rule(RuleSpec("NOZ.NECK_OD@1", "Diámetro exterior del cuello por tamaño", Grade.B, PUB,
               ("nozzles[*].neck_outside_diameter",), source="ASME B36.10M (diámetros exteriores de tubo)"))
def neck_od(ctx):
    for n in ctx.model.nozzles:
        if mm(n.neck_outside_diameter) is not None:
            continue
        nps = nozzle_nps(n)
        if nps is None or not PIPE.is_standard_nps(nps):
            continue
        yield Proposal(_p(n, "neck_outside_diameter"), PIPE.pipe_od(nps), "mm", Grade.B, "NOZ.NECK_OD@1", PUB,
                       [_p(n, "size")], f"Tubo NPS {fmt(nps, 2)}: OD {fmt(PIPE.pipe_od(nps))} mm",
                       source="ASME B36.10M")


@rule(RuleSpec("NOZ.FLANGE_TYPE_BY_SIZE@1", "Tipo de brida por tamaño (regla del proyecto)", Grade.B,
               Scope.PROJECT, ("nozzles[*].flange_type",), source="parámetro lwn_max_nps"))
def flange_type(ctx):
    limit, scope, src = ctx.param_scope("lwn_max_nps")
    big, _, _ = ctx.param_scope("flange_type_above_lwn")
    if limit is None:
        return
    for n in ctx.model.nozzles:
        if n.flange_type.value is not None:
            continue
        nps = nozzle_nps(n)
        if nps is None:
            continue
        if nps <= float(limit):
            val, why = "LWN", f"NPS {fmt(nps, 2)} ≤ {fmt(float(limit), 2)}: cuello largo (LWN)"
        elif big:
            val, why = str(big), f"NPS {fmt(nps, 2)} > {fmt(float(limit), 2)}: {big}"
        else:
            continue
        yield Proposal(_p(n, "flange_type"), val, None, Grade.B, "NOZ.FLANGE_TYPE_BY_SIZE@1", scope,
                       [_p(n, "size")], why, source=src)


@rule(RuleSpec("NOZ.FACING_DEFAULT@1", "Cara de brida por defecto del proyecto", Grade.B, Scope.PROJECT,
               ("nozzles[*].facing",), source="parámetro default_facing"))
def facing(ctx):
    val, scope, src = ctx.param_scope("default_facing")
    if not val:
        return
    for n in ctx.model.nozzles:
        if n.facing.value is None and n.size.value is not None:
            yield Proposal(_p(n, "facing"), str(val), None, Grade.B, "NOZ.FACING_DEFAULT@1", scope, [],
                           f"Cara {val} salvo indicación contraria", source=src)


@rule(RuleSpec("NOZ.MIN_CLASS@1", "Clase mínima que aguanta P y T de diseño", Grade.C, PUB,
               ("nozzles[*].rating",), source="ASME B16.5, tabla presión–temperatura"))
def min_class(ctx):
    d = ctx.model.design
    p, t = d.design_pressure.si_value, d.design_temperature.si_value
    if p is None or t is None or p <= 0:
        return
    pb = p / 1e5
    mat = d.material_nozzles.value or d.material_shell.value
    try:
        c = FL.min_class_for(pb, t, mat)
    except KeyError:
        return
    if c is None:
        return
    nxt = FL.step_class(c, 1)
    for n in ctx.model.nozzles:
        if n.rating.value is not None or (n.rating_system.value or "ASME").upper() != "ASME":
            continue
        alts = {str(c): 0.65} | ({str(nxt): 0.35} if nxt != c else {})
        yield Proposal(_p(n, "rating"), c, None, Grade.C, "NOZ.MIN_CLASS@1", PUB,
                       ["design.design_pressure", "design.design_temperature", "design.material_shell"],
                       f"Clase mínima para {fmt(pb, 2)} bar g a {fmt(t, 0)} °C: {c}. Es un mínimo; "
                       f"el proyecto puede fijar más (\"flanges shall not limit MAWP\").",
                       source="ASME B16.5 P–T", alternatives=alts)


def _flange(n):
    nps = nozzle_nps(n)
    if nps is None or n.rating.value is None or not FL.is_standard_rating(int(n.rating.value)):
        return None, None
    if (n.rating_system.value or "ASME").upper() != "ASME":
        return None, None
    try:
        return nps, FL.flange(nps, int(n.rating.value))
    except KeyError:
        return None, None


@rule(RuleSpec("NOZ.FLANGE_DIMS@1", "Dimensiones de brida por tamaño y clase", Grade.B, PUB,
               ("nozzles[*].flange_*",), source="ASME B16.5 (WN)", kind="derive"))
def flange_dims(ctx):
    series, _, src = ctx.param_scope("b1647_series")
    for n in ctx.model.nozzles:
        nps, fd = _flange(n)
        if fd is None:
            continue
        ins = [_p(n, "size"), _p(n, "rating")]
        if fd.estimated:
            g, why = Grade.D, (f"NPS {fmt(nps, 0)} > 24: B16.47{(' serie ' + str(series)) if series else ''} "
                               f"no tabulada; dimensiones extrapoladas de NPS 24")
        else:
            g, why = Grade.B, f"B16.5 clase {n.rating.value}, NPS {fmt(nps, 2)}"
        for key, val, unit in (("flange_od", fd.od, "mm"), ("flange_thickness", fd.thickness, "mm"),
                               ("bolt_circle", fd.bolt_circle, "mm"), ("bolt_count", fd.bolt_count, None),
                               ("bolt_diameter", fd.bolt_diameter, "mm")):
            yield Derived(_p(n, key), round(val, 1) if isinstance(val, float) else val, unit, g,
                          "NOZ.FLANGE_DIMS@1", PUB, ins, why, source=src if fd.estimated else "ASME B16.5")


@rule(RuleSpec("NOZ.STUD_LENGTH@1", "Longitud de espárragos de brida", Grade.C, PUB, ("nozzles[*].stud_length",),
               source="Método de cálculo de longitud de pernos (ASME B16.5 Ap. C, ASTM F704)", kind="derive"))
def stud_length(ctx):
    """L = 2·(espesor de brida con resalte) + junta + 2·tuerca pesada + 2·(hilos por fuera)·paso."""
    gasket = float(ctx.params.get("gasket_thickness_mm", 3.2))
    threads, t_scope, t_src = ctx.param_scope("threads_protrusion")
    threads = int(threads or 2)
    nutf = float(ctx.params.get("heavy_nut_height_factor", 1.0))
    rnd = float(ctx.params.get("stud_length_round_mm", 5))
    for n in ctx.model.nozzles:
        if (n.facing.value or "RF").upper() == "RTJ":
            continue
        nps, fd = _flange(n)
        if fd is None or fd.estimated:
            continue
        d_in = fd.bolt_diameter / IN
        tpi = next((v for k, v in _TPI.items() if abs(k - d_in) < 0.02), 8)
        pitch = IN / tpi
        L = 2 * fd.thickness + gasket + 2 * nutf * fd.bolt_diameter + 2 * threads * pitch
        L = math.ceil(L / rnd) * rnd
        scope = t_scope if t_scope in (Scope.PROJECT, Scope.EQUIPMENT, Scope.CLIENT, Scope.COMPANY) else PUB
        yield Derived(_p(n, "stud_length"), L, "mm", Grade.C, "NOZ.STUD_LENGTH@1", scope,
                      [_p(n, "size"), _p(n, "rating"), _p(n, "facing")],
                      f"2 × {fmt(fd.thickness)} (bridas) + {fmt(gasket)} (junta) + 2 × {fmt(nutf * fd.bolt_diameter)} "
                      f"(tuercas) + 2 × {threads} hilos × {fmt(pitch, 2)} → {fmt(L, 0)} mm "
                      f"({fd.bolt_count} espárragos de {fmt(d_in, 3)}″, {tpi} hilos/pulgada)",
                      source=t_src or "B16.5 Ap. C")


@rule(RuleSpec("NOZ.SIBLING_MODE@1", "Clase y cara como las del resto de boquillas del equipo", Grade.B,
               Scope.EQUIPMENT, ("nozzles[*].rating", "nozzles[*].facing"),
               source="Mismo plano: las boquillas de un recipiente comparten clase y cara salvo excepción"))
def sibling_mode(ctx):
    nozzles = ctx.model.nozzles
    for fld in ("rating", "facing"):
        read = [getattr(n, fld) for n in nozzles if getattr(n, fld).value is not None
                and getattr(n, fld).method.value != "inferred"]
        if len(read) < 2:
            continue
        counts: dict = {}
        for f in read:
            counts[f.value] = counts.get(f.value, 0) + 1
        val, k = max(counts.items(), key=lambda kv: (kv[1], str(kv[0])))
        share = k / len(read)
        if share < 0.6:
            continue
        for n in nozzles:
            if getattr(n, fld).value is not None:
                continue
            others = {str(v): round(c / len(read), 2) for v, c in counts.items()}
            yield Proposal(_p(n, fld), val, None, Grade.B, "NOZ.SIBLING_MODE@1", Scope.EQUIPMENT,
                           [_p(o, fld) for o in nozzles if o is not n and getattr(o, fld).value is not None][:6],
                           f"{k} de {len(read)} boquillas del equipo son {fld} {val}", alternatives=others,
                           confidence=round(0.92 * share, 3))

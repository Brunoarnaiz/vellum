"""Geometría cerrada (grado A): identidades que no dependen de ninguna norma."""
from __future__ import annotations

from vellum.core.contrato import fisica as PH
from vellum.core.normas.fondos import standard_depth
from vellum.core.contrato.esquema import HeadType, mm
from vellum.fase03_inferencia.reglas.base import Check, Grade, Proposal, RuleSpec, Scope
from vellum.fase03_inferencia.reglas.registro import rule
from vellum.fase03_inferencia.reglas.catalogo._util import fmt, is_vessel

PHY = Scope.PHYSICS


@rule(RuleSpec("GEOM.SHELL_IDENTITY@1", "OD = ID + 2t", Grade.A, PHY,
               ("shell.outside_diameter", "shell.inside_diameter", "shell.thickness")))
def shell_identity(ctx):
    sh = ctx.model.shell
    od, idia, t = mm(sh.outside_diameter), mm(sh.inside_diameter), mm(sh.thickness)
    if od is None and idia is not None and t is not None:
        yield Proposal("shell.outside_diameter", idia + 2 * t, "mm", Grade.A, "GEOM.SHELL_IDENTITY@1", PHY,
                       ["shell.inside_diameter", "shell.thickness"], f"OD = ID + 2t = {fmt(idia)} + 2 × {fmt(t)}")
    elif idia is None and od is not None and t is not None:
        yield Proposal("shell.inside_diameter", od - 2 * t, "mm", Grade.A, "GEOM.SHELL_IDENTITY@1", PHY,
                       ["shell.outside_diameter", "shell.thickness"], f"ID = OD − 2t = {fmt(od)} − 2 × {fmt(t)}")
    elif t is None and od is not None and idia is not None and od > idia:
        yield Proposal("shell.thickness", (od - idia) / 2, "mm", Grade.A, "GEOM.SHELL_IDENTITY@1", PHY,
                       ["shell.outside_diameter", "shell.inside_diameter"], f"t = (OD − ID) / 2")


@rule(RuleSpec("GEOM.SHELL_IDENTITY_CHECK@1", "OD, ID y t coherentes", Grade.A, PHY,
               ("shell.outside_diameter", "shell.inside_diameter", "shell.thickness"), kind="check"))
def shell_identity_check(ctx):
    sh = ctx.model.shell
    od, idia, t = mm(sh.outside_diameter), mm(sh.inside_diameter), mm(sh.thickness)
    if None in (od, idia, t):
        return
    tol = ctx.params.get("thickness_identity_tol_mm", 1.5)
    err = od - idia - 2 * t
    f = ["shell.outside_diameter", "shell.inside_diameter", "shell.thickness"]
    yield Check("GEOM.SHELL_IDENTITY_CHECK@1", f, abs(err) <= tol,
                f"OD − ID − 2t = {fmt(err)} mm (OD {fmt(od)}, ID {fmt(idia)}, t {fmt(t)})",
                severity="error", expected=idia + 2 * t, actual=od)


def _sf(head) -> float:
    return mm(head.straight_flange) or 0.0


@rule(RuleSpec("GEOM.TL_FROM_SECTIONS@1", "TL-TL = suma de tramos", Grade.A, PHY, ("shell.tangent_length",)))
def tl_from_sections(ctx):
    m = ctx.model
    secs = m.shell.sections
    if not secs or mm(m.shell.tangent_length) is not None:
        return
    ls = [mm(s.length) for s in secs]
    if any(x is None for x in ls):
        return
    paths = [f"shell.sections[{i}].length" for i in range(len(secs))]
    yield Proposal("shell.tangent_length", sum(ls), "mm", Grade.A, "GEOM.TL_FROM_SECTIONS@1", PHY, paths,
                   f"TL-TL = suma de {len(ls)} tramos = {fmt(sum(ls))} mm")


@rule(RuleSpec("GEOM.TL_SECTIONS_CHECK@1", "TL-TL frente a tramos", Grade.A, PHY, ("shell.tangent_length",),
               kind="check"))
def tl_sections_check(ctx):
    m = ctx.model
    tl, secs = mm(m.shell.tangent_length), m.shell.sections
    if tl is None or not secs or any(mm(s.length) is None for s in secs):
        return
    s = sum(mm(x.length) for x in secs)
    tol = ctx.params.get("tl_sum_tol", 0.005) * tl
    with_sf = s + _sf(m.bottom_head) + _sf(m.top_head)
    ok = abs(tl - s) <= tol or abs(tl - with_sf) <= tol
    fields = ["shell.tangent_length"] + [f"shell.sections[{i}].length" for i in range(len(secs))]
    yield Check("GEOM.TL_SECTIONS_CHECK@1", fields, ok,
                f"TL-TL {fmt(tl)} mm frente a suma de tramos {fmt(s)} mm"
                + (f" (con pestañas {fmt(with_sf)} mm)" if with_sf != s else ""),
                severity="error", expected=s, actual=tl)


@rule(RuleSpec("GEOM.CAPACITY@1", "Capacidad = volumen interior", Grade.A, PHY, ("design.capacity",)))
def capacity_fill(ctx):
    m = ctx.model
    if not is_vessel(m) or m.design.capacity.value is not None:
        return
    v = PH.capacity_m3(m)
    if v is None:
        return
    ins = ["shell.inside_diameter", "shell.tangent_length", "bottom_head.type", "top_head.type"]
    yield Proposal("design.capacity", round(v, 3), "m3", Grade.A, "GEOM.CAPACITY@1", PHY, ins,
                   f"Volumen de envolvente + fondos = {fmt(v, 2)} m³")


@rule(RuleSpec("GEOM.CAPACITY_CHECK@1", "Capacidad declarada frente a geometría", Grade.A, PHY,
               ("design.capacity",), kind="check"))
def capacity_check(ctx):
    m = ctx.model
    cap = m.design.capacity.si_value
    v = PH.capacity_m3(m) if is_vessel(m) else None
    if cap is None or v is None or m.design.capacity.method.value == "inferred":
        return
    err = abs(v - cap) / cap
    yield Check("GEOM.CAPACITY_CHECK@1", ["design.capacity", "shell.inside_diameter", "shell.tangent_length"],
                err <= 0.05, f"Capacidad declarada {fmt(cap, 2)} m³ frente a {fmt(v, 2)} m³ por geometría",
                severity="error" if err > 0.15 else "warning", expected=v, actual=cap)


@rule(RuleSpec("GEOM.HEAD_DEPTH@1", "Profundidad del fondo por su tipo", Grade.A, PHY,
               ("bottom_head.depth", "top_head.depth")))
def head_depth(ctx):
    m = ctx.model
    idia = PH.inside_diameter(m)
    if idia is None or not is_vessel(m):
        return
    secs = m.shell.sections
    d_by_pos = {"bottom": (mm(secs[0].inside_diameter) if secs else None) or idia,
                "top": ((mm(secs[-1].inside_diameter_top) or mm(secs[-1].inside_diameter)) if secs else None) or idia}
    for pos in ("bottom", "top"):
        idia = d_by_pos[pos]
        h = getattr(m, f"{pos}_head")
        ht = h.type.value
        if ht is None or mm(h.depth) is not None or ht in (HeadType.FLAT, HeadType.NONE, HeadType.CONE_ROOF,
                                                            HeadType.DOME_ROOF, HeadType.CONICAL):
            continue
        if h.type.method.value == "inferred" and not h.type.inference:
            continue
        try:
            d = standard_depth(ht, idia)
        except Exception:  # tipo sin perfil estándar
            continue
        yield Proposal(f"{pos}_head.depth", round(d, 1), "mm", Grade.A, "GEOM.HEAD_DEPTH@1", PHY,
                       [f"{pos}_head.type", "shell.inside_diameter"],
                       f"Profundidad interior de un fondo {ht.value} de ID {fmt(idia)} mm")


@rule(RuleSpec("CONV.PROJECTION_REFERENCE@1", "Referencia de las proyecciones según la nota del plano", Grade.B,
               Scope.EQUIPMENT, ("conventions.projection_reference",), source="parámetro projection_reference"))
def projection_reference(ctx):
    val, scope, src = ctx.param_scope("projection_reference")
    f = ctx.model.conventions.projection_reference
    if not val or (f.value is not None and not (f.method.value == "inferred" and f.inference is None)):
        return
    yield Proposal("conventions.projection_reference", val, None, Grade.B, "CONV.PROJECTION_REFERENCE@1", scope, [],
                   f"Las proyecciones se miden desde {'el eje' if val == 'axis' else val}, según nota del plano",
                   source=src)

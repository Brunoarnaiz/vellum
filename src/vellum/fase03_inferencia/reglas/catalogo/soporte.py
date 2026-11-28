"""Soportes y anclajes: faldón, pernos de anclaje y silletas."""
from __future__ import annotations

from vellum.core.contrato import fisica as PH
from vellum.core.contrato.esquema import EquipmentType, SupportType, mm
from vellum.fase03_inferencia.reglas.base import Check, Derived, Grade, Proposal, RuleSpec, Scope
from vellum.fase03_inferencia.reglas.registro import rule
from vellum.fase03_inferencia.reglas.catalogo._util import fmt, metric_diameter

PUB, PHY = Scope.PUBLIC, Scope.PHYSICS


@rule(RuleSpec("SUP.SKIRT_OD@1", "OD del faldón = OD de la envolvente", Grade.D, PUB,
               ("support.skirt.outside_diameter",), source="Práctica habitual (faldón alineado con la envolvente)"))
def skirt_od(ctx):
    sk = ctx.model.support.skirt
    if sk is None or mm(sk.outside_diameter) is not None:
        return
    od = PH.outside_diameter(ctx.model)
    if od is None:
        return
    yield Proposal("support.skirt.outside_diameter", od, "mm", Grade.D, "SUP.SKIRT_OD@1", PUB,
                   ["shell.inside_diameter", "shell.thickness"],
                   "Faldón soldado a tope con la envolvente: mismo OD (puede ser distinto si va solapado)")


@rule(RuleSpec("SUP.ANCHOR_SERIES@1", "Talla de perno de anclaje de serie métrica", Grade.B, PUB,
               ("support.skirt.bolt_size",), source="ISO 261", kind="check"))
def anchor_series(ctx):
    sk = ctx.model.support.skirt
    if sk is None or not sk.bolt_size.value:
        return
    d = metric_diameter(sk.bolt_size.value)
    if d is None:
        return
    series = ctx.params.get("metric_coarse_pitch", {})
    ok = int(d) in {int(k) for k in series} and float(d).is_integer()
    near = min((int(k) for k in series), key=lambda k: abs(k - d)) if series else None
    yield Check("SUP.ANCHOR_SERIES@1", ["support.skirt.bolt_size"], ok,
                f"Perno de anclaje {sk.bolt_size.value}: " + ("talla de serie" if ok else
                                                              f"no es talla de la serie métrica gruesa"
                                                              f" (la más próxima es M{near})"),
                scope=PUB, severity="warning", source="ISO 261", actual=sk.bolt_size.value,
                expected=f"M{near}" if not ok else None,
                hypothesis=None if ok else f"¿errata por M{near}? Compruébalo con la HDM")


@rule(RuleSpec("SUP.ANCHOR_COUNT@1", "Número de pernos de anclaje múltiplo habitual", Grade.D, PUB,
               ("support.skirt.bolt_count",), kind="check"))
def anchor_count(ctx):
    sk = ctx.model.support.skirt
    if sk is None or sk.bolt_count.value is None:
        return
    k, scope, src = ctx.param_scope("anchor_bolts_multiple_of")
    k = int(k or 4)
    n = int(sk.bolt_count.value)
    yield Check("SUP.ANCHOR_COUNT@1", ["support.skirt.bolt_count"], n % k == 0 and n >= k,
                f"{n} pernos de anclaje (habitual: múltiplo de {k})", scope=scope, source=src, actual=n)


@rule(RuleSpec("SUP.BOLT_CIRCLE_RANGE@1", "Círculo de pernos entre faldón y anillo base", Grade.A, PHY,
               ("support.skirt.bolt_circle",), kind="check"))
def bolt_circle(ctx):
    m = ctx.model
    sk = m.support.skirt
    if sk is None or mm(sk.bolt_circle) is None:
        return
    bc = mm(sk.bolt_circle)
    lo = mm(sk.outside_diameter) or PH.outside_diameter(m)
    hi = mm(sk.base_ring_od)
    if lo is None:
        return
    ok = bc > lo and (hi is None or bc < hi)
    rng = f"entre {fmt(lo)} (faldón)" + (f" y {fmt(hi)} (anillo base)" if hi else "")
    yield Check("SUP.BOLT_CIRCLE_RANGE@1", ["support.skirt.bolt_circle", "support.skirt.base_ring_od",
                                            "shell.inside_diameter"], ok,
                f"Círculo de pernos {fmt(bc)} mm; debe quedar {rng}", severity="error", actual=bc)


@rule(RuleSpec("SUP.ANCHOR_PROJECTION@1", "Longitud de perno de anclaje sobre la cimentación", Grade.B, PUB,
               ("support.skirt.anchor_projection",), kind="derive",
               source="Suma de piezas: anillo base + grout + arandela + tuerca + hilos"))
def anchor_projection(ctx):
    sk = ctx.model.support.skirt
    if sk is None:
        return
    d = metric_diameter(sk.bolt_size.value)
    ring = mm(sk.base_ring_thickness)
    if d is None or ring is None:
        return
    pitch = ctx.params.get("metric_coarse_pitch", {}).get(int(d)) or ctx.params.get("metric_coarse_pitch", {}).get(
        str(int(d)))
    if pitch is None:
        return
    nut = float(ctx.params.get("nut_height_factor", 0.8)) * d
    washer = float(ctx.params.get("washer_thickness_factor", 0.15)) * d
    threads, t_scope, t_src = ctx.param_scope("threads_protrusion")
    threads = int(threads or 2)
    grout, g_scope, g_src = ctx.param_scope("anchor_grout_mm")
    chair, _, _ = ctx.param_scope("anchor_chair_plate_mm")
    nuts = int(ctx.params.get("anchor_nuts", 2))
    total = ring + (grout or 0) + (chair or 0) + washer + nuts * nut + threads * pitch
    parts = [f"anillo {fmt(ring)}"] + ([f"grout {fmt(grout)}"] if grout else []) + \
            ([f"silla {fmt(chair)}"] if chair else []) + \
            [f"arandela {fmt(washer)}", f"{nuts} tuercas × {fmt(nut)}", f"{threads} hilos × {fmt(pitch, 1)}"]
    grade = Grade.B if grout is not None else Grade.C
    scope = g_scope if grout is not None else (t_scope if t_src else PUB)
    yield Derived("support.skirt.anchor_projection", round(total), "mm", grade, "SUP.ANCHOR_PROJECTION@1", scope,
                  ["support.skirt.bolt_size", "support.skirt.base_ring_thickness"],
                  " + ".join(parts) + f" = {fmt(total, 0)} mm"
                  + ("" if grout is not None else " (sin grout: falta anchor_grout_mm del proyecto)"),
                  source=g_src or t_src)
    k, k_scope, k_src = ctx.param_scope("anchor_embedment_d")
    if k is None:
        yield Derived("support.skirt.anchor_embedment", None, "mm", Grade.D, "SUP.ANCHOR_EMBEDMENT@1", PUB,
                      ["support.skirt.bolt_size"],
                      "Empotramiento: lo fija la cimentación (a menudo «by others»). Añade anchor_embedment_d "
                      "en la capa de empresa o proyecto para calcularlo.")
    else:
        emb = float(k) * d
        yield Derived("support.skirt.anchor_embedment", round(emb), "mm", Grade.B, "SUP.ANCHOR_EMBEDMENT@1", k_scope,
                      ["support.skirt.bolt_size"], f"{fmt(float(k))} × d = {fmt(emb, 0)} mm", source=k_src)
        yield Derived("support.skirt.anchor_length", round(emb + total), "mm", Grade.B, "SUP.ANCHOR_LENGTH@1",
                      k_scope, ["support.skirt.bolt_size", "support.skirt.base_ring_thickness"],
                      f"Empotramiento {fmt(emb, 0)} + proyección {fmt(total, 0)} = {fmt(emb + total, 0)} mm",
                      source=k_src)


@rule(RuleSpec("SUP.SADDLE_POSITION@1", "Silletas a no más de 0,2·L de la línea de tangencia", Grade.C, PUB,
               ("support.saddles.positions",), source="Método de L. P. Zick (práctica de diseño de silletas)",
               kind="check"))
def saddle_position(ctx):
    m = ctx.model
    sd = m.support.saddles
    tl = mm(m.shell.tangent_length)
    if m.etype != EquipmentType.HORIZONTAL_VESSEL or sd is None or tl is None or not sd.positions:
        return
    if (m.support.type.value or SupportType.SADDLES) != SupportType.SADDLES:
        return
    for i, p in enumerate(sd.positions):
        x = mm(p)
        if x is None:
            continue
        a = min(x, tl - x)
        yield Check("SUP.SADDLE_POSITION@1", [f"support.saddles.positions[{i}]", "shell.tangent_length"],
                    a <= 0.2 * tl + 1, f"Silleta {i + 1} a {fmt(a)} mm de la TL más próxima (máx. 0,2·L = "
                                       f"{fmt(0.2 * tl, 0)} mm)", scope=PUB, actual=a, expected=0.2 * tl)

"""Fondos: tipo por defecto del proyecto y pestaña recta mínima."""
from __future__ import annotations

from vellum.core.contrato.esquema import HeadType, mm
from vellum.fase03_inferencia.reglas.base import Check, Grade, Proposal, RuleSpec, Scope
from vellum.fase03_inferencia.reglas.registro import rule
from vellum.fase03_inferencia.reglas.catalogo._util import fmt, is_vessel


def _unread(f) -> bool:
    """Vacío o puesto por un valor por defecto sin regla (no leído)."""
    return f.value is None or (f.method.value == "inferred" and f.inference is None and f.confidence < 0.5)


@rule(RuleSpec("HEAD.TYPE_DEFAULT@1", "Tipo de fondo por defecto del proyecto", Grade.B, Scope.PROJECT,
               ("bottom_head.type", "top_head.type"), source="parámetro default_head_type"))
def head_type(ctx):
    val, scope, src = ctx.param_scope("default_head_type")
    if not val or not is_vessel(ctx.model):
        return
    try:
        ht = HeadType(val)
    except ValueError:
        return
    for pos in ("bottom", "top"):
        f = getattr(ctx.model, f"{pos}_head").type
        if f.value is None:
            yield Proposal(f"{pos}_head.type", ht.value, None, Grade.B, "HEAD.TYPE_DEFAULT@1", scope, [],
                           f"Fondos {ht.value} por especificación", source=src)


@rule(RuleSpec("HEAD.STRAIGHT_FLANGE_MIN@1", "Pestaña recta mínima del proyecto", Grade.C, Scope.PROJECT,
               ("bottom_head.straight_flange", "top_head.straight_flange"), source="parámetro straight_flange_min_mm"))
def straight_flange(ctx):
    val, scope, src = ctx.param_scope("straight_flange_min_mm")
    if val is None or not is_vessel(ctx.model):
        return
    for pos in ("bottom", "top"):
        h = getattr(ctx.model, f"{pos}_head")
        if h.type.value in (HeadType.FLAT, HeadType.NONE, HeadType.CONE_ROOF, HeadType.DOME_ROOF):
            continue
        if mm(h.straight_flange) is None:
            yield Proposal(f"{pos}_head.straight_flange", float(val), "mm", Grade.C, "HEAD.STRAIGHT_FLANGE_MIN@1",
                           scope, [], f"Pestaña recta mínima del proyecto: {fmt(float(val))} mm (el fabricante puede "
                                      "dar más)", source=src, p05=float(val), p95=float(val) * 2)


@rule(RuleSpec("HEAD.STRAIGHT_FLANGE_CHECK@1", "Pestaña recta ≥ mínimo del proyecto", Grade.C, Scope.PROJECT,
               ("bottom_head.straight_flange", "top_head.straight_flange"), kind="check"))
def straight_flange_check(ctx):
    val, scope, src = ctx.param_scope("straight_flange_min_mm")
    if val is None:
        return
    for pos in ("bottom", "top"):
        f = getattr(ctx.model, f"{pos}_head").straight_flange
        if f.value is None or f.method.value == "inferred":
            continue
        sf = mm(f)
        yield Check("HEAD.STRAIGHT_FLANGE_CHECK@1", [f"{pos}_head.straight_flange"], sf + 1e-6 >= float(val),
                    f"Pestaña recta {fmt(sf)} mm frente a mínimo {fmt(float(val))} mm", scope=scope, source=src,
                    actual=sf, expected=float(val))

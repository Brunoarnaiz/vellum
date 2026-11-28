"""Datos de diseño, materiales y pesos."""
from __future__ import annotations

import re

from vellum.core.contrato import fisica as PH
from vellum.core.contrato.esquema import EquipmentType
from vellum.core.normas import materiales as MAT
from vellum.fase03_inferencia.reglas.base import Check, Grade, Proposal, RuleSpec, Scope
from vellum.fase03_inferencia.reglas.registro import rule
from vellum.fase03_inferencia.reglas.catalogo._util import fmt, is_vessel

PUB, PHY = Scope.PUBLIC, Scope.PHYSICS


def _rt_class(text: str) -> str | None:
    t = (text or "").upper()
    if re.search(r"\b(FULL|TOTAL|100\s*%|RT\s*-?\s*1)\b", t):
        return "full"
    if re.search(r"\b(SPOT|PARCIAL|PARTIAL|10\s*%|RT\s*-?\s*2)\b", t):
        return "spot"
    if re.search(r"\b(NONE|NO|NINGUNA|RT\s*-?\s*4)\b", t):
        return "none"
    return None


@rule(RuleSpec("DES.JOINT_EFFICIENCY@1", "Eficiencia de junta por radiografía", Grade.B, PUB,
               ("design.joint_efficiency",), source="ASME VIII-1 UW-12"))
def joint_efficiency(ctx):
    d = ctx.model.design
    if d.joint_efficiency.value is not None or not d.radiography.value:
        return
    cls = _rt_class(d.radiography.value)
    table, scope, src = ctx.param_scope("joint_efficiency_by_rt")
    if cls is None or not table or cls not in table:
        return
    yield Proposal("design.joint_efficiency", float(table[cls]), "", Grade.B, "DES.JOINT_EFFICIENCY@1", scope,
                   ["design.radiography"], f"Radiografía «{d.radiography.value}» → E = {table[cls]}", source=src)


@rule(RuleSpec("DES.TEST_PRESSURE@1", "Presión de prueba hidráulica mínima", Grade.C, PUB,
               ("design.test_pressure",), source="ASME VIII-1 UG-99(b) / EN 13445-5"))
def test_pressure(ctx):
    d = ctx.model.design
    p = d.design_pressure.si_value
    if d.test_pressure.value is not None or p is None or p <= 0 or not is_vessel(ctx.model) or             ctx.model.etype == EquipmentType.STORAGE_TANK:  # los tanques atmosféricos se prueban llenos de agua
        return
    code = (d.code.value or "").upper()
    key = "hydrotest_factor_en13445" if "13445" in code else "hydrotest_factor_asme"
    k, scope, src = ctx.param_scope(key)
    k = float(k)
    pb = p / 1e5
    yield Proposal("design.test_pressure", round(k * pb, 2), "barg", Grade.C, "DES.TEST_PRESSURE@1", scope,
                   ["design.design_pressure", "design.code"],
                   f"{fmt(k, 2)} × {fmt(pb, 2)} bar g; cota inferior (falta la relación de tensiones y la columna "
                   f"de líquido)", source=src, p05=round(k * pb, 2), p95=round(k * pb * 1.3, 2))


@rule(RuleSpec("DES.HEAD_MATERIAL@1", "Material de fondos = material de envolvente", Grade.D, PUB,
               ("design.material_heads",), source="Práctica habitual"))
def head_material(ctx):
    d = ctx.model.design
    if d.material_heads.value is None and d.material_shell.value and is_vessel(ctx.model):
        yield Proposal("design.material_heads", d.material_shell.value, None, Grade.D, "DES.HEAD_MATERIAL@1", PUB,
                       ["design.material_shell"], "Fondos del mismo material que la envolvente (práctica habitual)")


@rule(RuleSpec("DES.NOZZLE_MATERIAL@1", "Material de boquillas según la envolvente", Grade.D, PUB,
               ("design.material_nozzles",), source="Correspondencias habituales de compra"))
def nozzle_material(ctx):
    d = ctx.model.design
    if d.material_nozzles.value is not None or not d.material_shell.value or not is_vessel(ctx.model):
        return
    table, scope, src = ctx.param_scope("nozzle_material_by_shell")
    if not table:
        return
    sh = d.material_shell.value.upper()
    key = ("stainless_316" if "316" in sh else "stainless_304") if MAT.is_stainless(sh) else "carbon"
    if key not in table:
        return
    yield Proposal("design.material_nozzles", table[key], None, Grade.D, "DES.NOZZLE_MATERIAL@1", scope,
                   ["design.material_shell"], f"Envolvente {d.material_shell.value} → boquillas {table[key]}",
                   source=src)


def _volume(m) -> tuple[float | None, list[str], str]:
    if m.design.capacity.si_value is not None and m.design.capacity.method.value != "inferred":
        return m.design.capacity.si_value, ["design.capacity"], "capacidad declarada"
    w = PH.WATER
    e, t = m.weights.empty.si_value, m.weights.test.si_value
    if e is not None and t is not None and t > e and m.weights.test.method.value != "inferred":
        return (t - e) / w, ["weights.test", "weights.empty"], "volumen que implica la prueba con agua"
    v = PH.capacity_m3(m)
    return v, ["shell.inside_diameter", "shell.tangent_length"], "volumen por geometría"


@rule(RuleSpec("WGT.TEST@1", "Peso de prueba = vacío + agua", Grade.A, PHY, ("weights.test",)))
def test_weight(ctx):
    m = ctx.model
    e = m.weights.empty.si_value
    if m.weights.test.value is not None or e is None or not is_vessel(m):
        return
    if m.design.capacity.si_value is not None:
        v, src = m.design.capacity.si_value, ["design.capacity"]
    else:
        v, src = PH.capacity_m3(m), ["shell.inside_diameter", "shell.tangent_length"]
    if v is None:
        return
    w = float(ctx.params.get("water_density", 1000.0))
    yield Proposal("weights.test", round(e + w * v), "kg", Grade.A, "WGT.TEST@1", PHY, ["weights.empty"] + src,
                   f"{fmt(e, 0)} kg + {fmt(v, 2)} m³ × {fmt(w, 0)} kg/m³")


@rule(RuleSpec("WGT.EMPTY_PRIOR@1", "Peso en vacío desde el acero calculado", Grade.D, PUB, ("weights.empty",),
               source="parámetro empty_weight_factor"))
def empty_weight(ctx):
    m = ctx.model
    if m.weights.empty.value is not None or not is_vessel(m):
        return
    steel = PH.steel_weight_kg(m)
    f, scope, src = ctx.param_scope("empty_weight_factor")
    if steel is None or not f:
        return
    yield Proposal("weights.empty", round(steel * f["p50"]), "kg", Grade.D, "WGT.EMPTY_PRIOR@1", scope,
                   ["shell.inside_diameter", "shell.thickness", "shell.tangent_length", "design.material_shell"],
                   f"Acero de envolvente y fondos {fmt(steel, 0)} kg × factor {f['p50']} ({src or 'prior'})",
                   source=src, p05=round(steel * f["p05"]), p95=round(steel * f["p95"]))


@rule(RuleSpec("WGT.IMPLIED_DENSITY@1", "Peso de operación compatible con el fluido", Grade.A, PHY,
               ("weights.operating", "design.fluid_density"), kind="check"))
def implied_density(ctx):
    """Un recipiente no puede pesar en operación más que lleno del fluido declarado."""
    m = ctx.model
    e, o = m.weights.empty.si_value, m.weights.operating.si_value
    rho = m.design.fluid_density.si_value
    if e is None or o is None or rho is None or not is_vessel(m) or o <= e:
        return
    v, vpaths, vwhy = _volume(m)
    if not v:
        return
    implied = (o - e) / v
    tol = float(ctx.params.get("implied_density_tol", 0.15))
    ok = implied <= rho * (1 + tol)
    w = float(ctx.params.get("water_density", 1000.0))
    hyp = None
    if not ok:
        hyp = (f"La densidad implícita ({fmt(implied, 0)} kg/m³) cuadra con agua"
               if abs(implied - w) / w <= 0.05 else
               f"La densidad implícita es {fmt(implied, 0)} kg/m³") + \
              ": el peso de operación se calculó con otro fluido, o el dato de densidad o de peso tiene una errata"
    yield Check("WGT.IMPLIED_DENSITY@1", ["weights.operating", "design.fluid_density", "weights.empty"] + vpaths,
                ok, f"Operación {fmt(o, 0)} kg − vacío {fmt(e, 0)} kg en {fmt(v, 1)} m³ ({vwhy}) implica "
                    f"{fmt(implied, 0)} kg/m³; densidad declarada {fmt(rho, 0)} kg/m³",
                severity="error", expected=rho, actual=implied, hypothesis=hyp)

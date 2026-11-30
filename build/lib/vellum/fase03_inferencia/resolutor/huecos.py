"""Huecos: lo que el plano no escribe, propuesto desde las lecturas cruzadas para el motor de inferencia.

``proposals(readings, equipment, other)`` corre ``gap_resolver`` (lecturas de esta revisión, de la otra revisión del
mismo equipo y el maestro de equipos), pasa su JSON por ``compat.to_equipment_model`` y devuelve, como
``vellum.fase03_inferencia.reglas.base.Proposal``, los valores **inferidos** (nunca los leídos) de los campos de ``FIELDS``. El motor
(``ENG.infer(extra=…)``) solo los aplica en campos vacíos y los hace competir por grado con sus reglas: a igualdad
gana la regla de ``ga2model/infer``. Así las reglas que dependen de ellos encadenan (fondo = virola, OD del faldón…).

Se queda fuera lo que ``ga2model/infer`` ya hace igual o mejor medido con los 20 crudos reales: espesor y
profundidad de fondos (HEAD.THICKNESS_EQ_SHELL acierta 80V01 y BF-C-0001 con el espesor de virola de aquí), espesor
del anillo base (2 × faldón: 40 = referencia de BF-C-0001; aquí salía 28), OD de
cuello, tipo y cara de brida (reglas de proyecto) y la orientación desde la planta de a_to_em (va antes del motor:
aquí solo se rellenan las que siguen vacías).
"""
from __future__ import annotations

import re
from typing import Any

from vellum.core.contrato import esquema as S
from vellum.fase03_inferencia.reglas.base import Grade, Proposal, Scope

FIELDS = [re.compile(p) for p in (
    r"^shell\.(thickness|inside_diameter|tangent_length|height)$",
    r"^support\.(skirt|saddles|legs)\.(?!base_ring_thickness$)[a-z_]+(\[\d+\])?$",  # anillo: 2 × faldón (em_to_b)
    r"^nozzles\[[^\]]+\]\.(size|rating|elevation|orientation|projection|radial_offset|position_x|position_y)$",
)]
_NOZ = re.compile(r"^nozzles\[([^\]]+)\]")


def _mark(k: str) -> str:
    k = str(k).strip().upper().replace(" ", "")
    return re.sub(r"(?<=[A-Z])0+(?=\d)", "", k)


def _reading_ids(model: dict):
    """Cita → lecturas en que se apoya. Un valor del resolutor de huecos cita lecturas («r:…») u otros parámetros
    («SHELL:1.thickness»); em_to_b necesita las lecturas, así que se sigue la cadena hasta ellas."""
    idx = {f"{c['id']}.{k}": p for c in model["components"] for k, p in c["params"].items() if isinstance(p, dict)}
    memo: dict[str, list[str]] = {}

    def rids(ref: str, seen: frozenset = frozenset()) -> list[str]:
        if ref.startswith("r:"):
            return [ref]
        if ref in memo:
            return memo[ref]
        if ref in seen or ref not in idx:
            return []
        out = sorted({r for s in idx[ref].get("src", []) for r in rids(str(s), seen | {ref})})
        memo[ref] = out
        return out
    return rids


def wanted(path: str) -> bool:
    return any(rx.match(path) for rx in FIELDS)


def proposals(readings: dict, equipment: dict | None = None, other: dict | None = None, *,
              extraction_id: str = "gaps", as_of: str | None = None) -> tuple[list[Proposal], list[str]]:
    """(propuestas, avisos). Un fallo aquí no para el pipeline: se devuelve el aviso y ninguna propuesta."""
    from vellum.core.contrato.capas.compat import to_equipment_model
    from vellum.fase03_inferencia.resolutor.gap_resolver import resolve as gap_resolve
    try:
        model = gap_resolve(readings, equipment or {}, extraction_id, other, as_of=as_of)
        em = to_equipment_model(model, readings)
    except Exception as e:  # noqa: BLE001 — los huecos son una ayuda, no una condición para resolver
        return [], [f"huecos: no se pudo calcular ({type(e).__name__}: {str(e)[:200]})"]
    cited = _reading_ids(model)
    here = {r["rid"] for r in readings["readings"]}
    of_mark: dict[str, str] = {}  # lectura de esta revisión que prueba que la boquilla existe
    for r in readings["readings"]:
        if r["entity"] == "NOZZLE":
            of_mark.setdefault(_mark(r["key"]), r["rid"])
    anchor = next((r["rid"] for r in readings["readings"] if r["entity"] == "EQUIPMENT"), None)
    out: list[Proposal] = []
    for path, f in S.flatten(em).items():
        inf = f.inference
        if f.value is None or inf is None or not wanted(path):
            continue
        path = _NOZ.sub(lambda m: f"nozzles[{_mark(m.group(1))}]", path)
        val: Any = f.value.value if hasattr(f.value, "value") and not isinstance(f.value, (int, float, str)) else f.value
        carried = inf.rule_id.startswith("REV.")
        ins = sorted({r for x in inf.inputs for r in cited(str(x))} & here)
        if not ins and carried:  # lo heredado cita lecturas del otro JSON: se cita la pieza en esta revisión
            m = _NOZ.match(path)
            ins = [x for x in ([of_mark.get(m.group(1))] if m else [anchor]) if x]
        out.append(Proposal(
            path=path, value=val, unit=getattr(f, "unit", None), grade=Grade(inf.grade), rule_id=inf.rule_id,
            scope=Scope.EQUIPMENT if carried else Scope.PUBLIC,
            inputs=ins,  # lecturas de esta revisión en que se apoya: em_to_b las pone en src
            explanation=(f.reason or inf.rule_id) + (" · heredado de la otra revisión: no cuenta para el delta"
                                                     if carried else ""),
            source="lecturas cruzadas (resolutor.gap_resolver)", p05=inf.p05, p95=inf.p95,
            alternatives=dict(inf.alternatives or {}), confidence=float(f.confidence)))
    out += _tangent_length(model, readings, em, cited, here)
    return out, []


def _tangent_length(model: dict, readings: dict, em: Any, cited, here: set[str]) -> list[Proposal]:
    """compat calcula tangent_length = s1 − s0 (COMPUTED, sin inferencia), así que la TL estimada (desde la boquilla
    más alta, H/D de tanques…) no saldría como propuesta: se toma de la s1 de la virola superior si no es leída. Sin
    ella em_to_b pone 3 × D (BP-T-710: 66 m de tanque; BW-C-0001: 7,5 m de columna con boquillas a 29 m)."""
    shells = [c for c in model["components"] if c["type"] == "SHELL"]
    if not shells:
        return []
    top = max(shells, key=lambda c: c["params"].get("s1", {}).get("v") or 0)
    p1, p0 = top["params"].get("s1"), min(shells, key=lambda c: c["params"]["s0"]["v"])["params"]["s0"]
    if not p1 or p1.get("b") in ("READ", "RECONCILED", "HUMAN", "DEFAULT") or not p1.get("grade"):
        return []
    tl = float(p1["v"]) - float(p0["v"])
    ins = sorted({r for x in p1.get("src", []) for r in cited(str(x))} & here)
    if not ins:
        return []
    lo, hi = p1.get("p05"), p1.get("p95")
    return [Proposal("shell.tangent_length", tl, "mm", Grade(p1["grade"]), p1.get("rule") or "SHELL.TL@1", Scope.PUBLIC,
                     ins, f"TL estimada ({p1.get('rule')})", source="lecturas cruzadas (resolutor.gap_resolver)",
                     p05=None if lo is None else float(lo) - float(p0["v"]),
                     p95=None if hi is None else float(hi) - float(p0["v"]), confidence=float(p1.get("conf", 0.3)))]

"""Backtest «ocultar y predecir»: se borra un campo leído, se infiere y se compara con el valor real.

Mide lo que el jurado y la empresa necesitan saber de la capa:

* **cobertura**: de los campos que una regla sabe rellenar, cuántos rellena;
* **acierto por grado**: exacto en categóricos, dentro de tolerancia en continuos;
* **acierto top-2** en categóricos con alternativas (la clase mínima puede no ser la elegida);
* **cobertura del intervalo** p05–p95 cuando la regla lo da.

Sobre equipos reales validados (versiones APPROVED de validated_extractions y modified_extractions) es la curva de aprendizaje de la empresa; aquí
corre sobre las muestras del repo para fijar la puerta de regresión (``bench/inferencia_linea_base.json``, con
``python -m vellum ficheros infer-backtest --check``).
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

from vellum.core.contrato import esquema as S
from vellum.fase03_inferencia.reglas.base import Params
from vellum.fase03_inferencia.reglas.motor import infer
from vellum.fase03_inferencia.reglas.registro import default_params, rules


@dataclass
class Trial:
    tag: str
    path: str
    truth: object
    pred: object
    grade: str | None
    rule_id: str | None
    hit: bool
    top2: bool
    in_interval: bool | None


def _targets() -> list[re.Pattern]:
    pats = []
    for spec, _ in rules("fill"):
        for t in spec.targets:
            rx = re.escape(t).replace(r"\[\*\]", r"\[[^\]]+\]").replace(r"\*", ".*")
            pats.append(re.compile(rx + "$"))
    return pats


def _match(path: str, pats: list[re.Pattern]) -> bool:
    return any(p.match(path) for p in pats)


def _equal(truth, pred, unit: str | None, path: str = "") -> bool:
    """Continuos: dentro del 2 % (5 % en pesos, que los planos redondean). Texto: igual, o una de las
    opciones de una propuesta «A / B»."""
    if truth is None or pred is None:
        return False
    tv = truth.value if hasattr(truth, "value") else truth
    pv = pred.value if hasattr(pred, "value") else pred
    if isinstance(tv, (int, float)) and isinstance(pv, (int, float)):
        rel = 0.05 if path.startswith("weights.") else 0.02
        return abs(float(tv) - float(pv)) <= max(2.0, rel * abs(float(tv)))
    t = str(tv).strip().upper()
    return t == str(pv).strip().upper() or t in [x.strip().upper() for x in str(pv).split("/")]


def fit_priors(models: Iterable[S.EquipmentModel]) -> dict:
    """Priors de empresa desde equipos validados: hoy, el factor peso en vacío / acero calculado."""
    from vellum.core.contrato import fisica as PH

    ratios = []
    for m in models:
        e, steel = m.weights.empty.si_value, PH.steel_weight_kg(m)
        if e and steel and m.weights.empty.method != S.Method.INFERRED:
            ratios.append(e / steel)
    if len(ratios) < 3:
        return {}
    rs = sorted(ratios)

    def q(p: float) -> float:
        i = p * (len(rs) - 1)
        lo, hi = int(i), min(int(i) + 1, len(rs) - 1)
        return round(rs[lo] + (rs[hi] - rs[lo]) * (i - lo), 3)

    return {"company": {"empty_weight_factor": {
        "value": {"p05": q(0.05), "p50": q(0.5), "p95": q(0.95)},
        "source": f"Ajustado con {len(rs)} equipos validados (peso en vacío / acero de envolvente y fondos)"}}}


def run(models: Iterable[S.EquipmentModel], params: Params | None = None, loo_fit: bool = True) -> dict:
    """``loo_fit``: los priors de empresa se ajustan con los demás equipos (dejando fuera el evaluado)."""
    from vellum.fase03_inferencia.reglas.registro import load_layers

    base = params or default_params()
    models = list(models)
    pats = _targets()
    trials: list[Trial] = []
    for i, m in enumerate(models):
        params = base
        if loo_fit:
            fitted = fit_priors(x for j, x in enumerate(models) if j != i)
            if fitted:
                params = load_layers(fitted, base.copy())
        for path, f in S.flatten(m).items():
            if f.value is None or f.method == S.Method.INFERRED or S.is_admin_path(path) or not _match(path, pats):
                continue
            masked = m.model_copy(deep=True)
            empty = type(f)()
            S.set_path(masked, path, empty)
            rep, done = infer(masked, params, check=False, diagnose=False)
            g = S.flatten(done).get(path)
            if g is None or g.inference is None:
                trials.append(Trial(m.tag_value, path, f.value, None, None, None, False, False, None))
                continue
            hit = _equal(f.value, g.value, f.unit, path)
            alts = list(g.inference.alternatives)[:2]
            top2 = hit or any(_equal(f.value, a, None, path) or _equal(f.value, _num(a), None, path) for a in alts)
            inint = None
            if g.inference.p05 is not None and g.inference.p95 is not None and f.si_value is not None:
                inint = g.inference.p05 - 1e-9 <= f.si_value <= g.inference.p95 + 1e-9
            trials.append(Trial(m.tag_value, path, _plain(f.value), _plain(g.value), g.inference.grade,
                                g.inference.rule_id, hit, top2, inint))
    return summarize(trials)


def _num(a: str):
    try:
        return float(a)
    except ValueError:
        return a


def _plain(v):
    return v.value if hasattr(v, "value") else v


def summarize(trials: list[Trial]) -> dict:
    n = len(trials)
    filled = [t for t in trials if t.grade is not None]
    by_grade: dict[str, dict] = {}
    for t in filled:
        g = by_grade.setdefault(t.grade, {"n": 0, "hit": 0, "top2": 0})
        g["n"] += 1
        g["hit"] += t.hit
        g["top2"] += t.top2
    for g in by_grade.values():
        g["accuracy"] = round(g["hit"] / g["n"], 3)
        g["top2_accuracy"] = round(g["top2"] / g["n"], 3)
    ints = [t.in_interval for t in filled if t.in_interval is not None]
    by_rule: dict[str, dict] = {}
    for t in filled:
        r = by_rule.setdefault(t.rule_id, {"n": 0, "hit": 0})
        r["n"] += 1
        r["hit"] += t.hit
    return {
        "masked": n,
        "filled": len(filled),
        "coverage": round(len(filled) / n, 3) if n else 0.0,
        "accuracy": round(sum(t.hit for t in filled) / len(filled), 3) if filled else 0.0,
        "by_grade": dict(sorted(by_grade.items())),
        "interval_coverage": round(sum(ints) / len(ints), 3) if ints else None,
        "by_rule": {k: {**v, "accuracy": round(v["hit"] / v["n"], 3)} for k, v in sorted(by_rule.items())},
        "misses": [asdict(t) for t in trials if t.grade is not None and not t.hit][:40],
    }


def to_markdown(res: dict) -> str:
    lines = ["### Backtest de la capa de inferencia («ocultar y predecir»)", "",
             f"{res['masked']} campos ocultados; la capa rellena {res['filled']} (cobertura {res['coverage']:.0%}); "
             f"acierto global {res['accuracy']:.0%}"
             + (f"; intervalo p05–p95 cubre el valor real el {res['interval_coverage']:.0%}"
                if res.get("interval_coverage") is not None else "") + ".", "",
             "| Grado | Rellenados | Acierto | Acierto top-2 |", "|---|---|---|---|"]
    for g, v in res["by_grade"].items():
        lines.append(f"| {g} | {v['n']} | {v['accuracy']:.0%} | {v['top2_accuracy']:.0%} |")
    lines += ["", "| Regla | n | Acierto |", "|---|---|---|"]
    for r, v in res["by_rule"].items():
        lines.append(f"| {r} | {v['n']} | {v['accuracy']:.0%} |")
    return "\n".join(lines)


def save(res: dict, path: str | Path) -> None:
    Path(path).write_text(json.dumps({k: v for k, v in res.items() if k != "misses"}, indent=1, ensure_ascii=False),
                          encoding="utf-8")

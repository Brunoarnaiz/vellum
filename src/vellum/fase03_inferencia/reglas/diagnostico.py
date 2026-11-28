"""Diagnóstico de causa mínima y pregunta mínima.

Cuando varias comprobaciones fallan, se buscan los **conjuntos mínimos de lecturas** que, si estuvieran mal,
explicarían todos los fallos (diagnóstico basado en modelos, Reiter 1987: conjuntos de impacto mínimos).
Cada lectura tiene una probabilidad de error ``1 − confianza``; un conjunto vale el producto de las suyas.

Para un campo con lecturas distintas en varios documentos (``Traced.conflicts``) se hace **arbitraje**: se
prueba cada lectura en el modelo y gana la que deja menos comprobaciones sin cumplir.
"""
from __future__ import annotations

import itertools
import math
from typing import Callable

from vellum.core.contrato import esquema as S
from vellum.fase03_inferencia.reglas.informe import Arbitration, Candidate, CheckItem, Diagnosis, Question

_NOT_READ = {S.Method.INFERRED, S.Method.COMPUTED}


def _p_wrong(f: S.Traced | None) -> float:
    if f is None:
        return 0.5
    return min(0.9, max(0.02, 1.0 - f.confidence))


def minimal_diagnoses(failed: list[CheckItem], flat: dict[str, S.Traced], max_size: int = 3,
                      max_candidates: int = 24) -> list[Diagnosis]:
    checks = []
    for c in failed:
        reads = [p for p in c.fields if p in flat and flat[p].value is not None and flat[p].method not in _NOT_READ]
        if reads:
            checks.append((c, set(reads)))
    if not checks:
        return []
    count: dict[str, int] = {}
    for _, fs in checks:
        for p in fs:
            count[p] = count.get(p, 0) + 1
    cands = sorted(count, key=lambda p: (-count[p], -_p_wrong(flat.get(p)), p))[:max_candidates]
    found: list[tuple[frozenset[str], float]] = []
    for size in range(1, max_size + 1):
        for combo in itertools.combinations(cands, size):
            s = frozenset(combo)
            if any(prev <= s for prev, _ in found):
                continue  # no es mínimo
            if all(s & fs for _, fs in checks):
                logp = sum(math.log(_p_wrong(flat.get(p))) - math.log(1 - _p_wrong(flat.get(p))) for p in s)
                found.append((s, logp))
        if len(found) >= 12:
            break
    if not found:
        return []
    mx = max(lp for _, lp in found)
    z = sum(math.exp(lp - mx) for _, lp in found)
    out = [Diagnosis(fields=sorted(s), probability=math.exp(lp - mx) / z,
                     explains=[c.rule_id for c, fs in checks if s & fs]) for s, lp in found]
    return sorted(out, key=lambda d: (-d.probability, len(d.fields), d.fields))


def is_decidable(diags: list[Diagnosis], ratio: float = 1.5) -> bool:
    if len(diags) <= 1:
        return True
    return diags[0].probability >= ratio * diags[1].probability


def arbitrate(model: S.EquipmentModel, path: str,
              run_checks: Callable[[S.EquipmentModel], list[CheckItem]]) -> Arbitration | None:
    f = S.flatten(model).get(path)
    if f is None or f.value is None or not f.conflicts:
        return None
    options = [(f.value, f.unit, f.source)] + [(c.value, c.unit or f.unit, c.source) for c in f.conflicts]
    cands = []
    for value, unit, src in options:
        m = model.model_copy(deep=True)
        try:
            S.set_path(m, path, type(f)(value=value, unit=unit) if unit is not None else type(f)(value=value))
        except Exception:
            continue
        fails = [c.rule_id for c in run_checks(m) if not c.ok]
        cands.append(Candidate(value=value, source=(src.doc + (f" p.{src.page}" if src and src.page else ""))
                               if src else None, failed_checks=sorted(fails)))
    if not cands:
        return None
    best = min(len(c.failed_checks) for c in cands)
    winners = [c for c in cands if len(c.failed_checks) == best]
    decidable = len(winners) == 1
    w = winners[0] if decidable else None
    if decidable:
        others = "; ".join(f"{c.value} ({c.source}) deja {len(c.failed_checks)} sin cumplir" for c in cands
                           if c is not w)
        expl = f"{w.value} ({w.source}) es la lectura coherente: deja {best} comprobaciones sin cumplir; {others}"
    else:
        expl = "Ninguna lectura deja el modelo más coherente que las otras: hace falta confirmarlo en el plano"
    return Arbitration(path=path, candidates=cands, winner=w.value if w else None, decidable=decidable,
                       explanation=expl)


def next_question(failed: list[CheckItem], diags: list[Diagnosis], arbs: list[Arbitration],
                  flat: dict[str, S.Traced]) -> Question | None:
    """La pregunta que más incoherencias cierra. Prioridad: un arbitraje (dos lecturas en conflicto),
    luego la lectura que aparece en más diagnósticos ponderados por probabilidad."""
    def where(p: str) -> str | None:
        f = flat.get(p)
        if f is None or f.source is None:
            return None
        s = f.source
        return f"{s.doc}" + (f", p. {s.page}" if s.page else "")

    if arbs:
        a = max(arbs, key=lambda a: max(len(c.failed_checks) for c in a.candidates))
        closes = sorted({r for c in a.candidates for r in c.failed_checks})
        if a.decidable:
            prompt = f"¿Confirmas {a.path} = {a.winner}? Es la lectura coherente con el resto del equipo"
        else:
            prompt = f"¿Cuál es el valor correcto de {a.path}: " + " o ".join(
                f"{c.value} ({c.source})" for c in a.candidates) + "?"
        return Question(path=a.path, prompt=prompt, where=where(a.path), closes=closes)
    if not diags:
        return None
    score: dict[str, float] = {}
    for d in diags:
        for p in d.fields:
            score[p] = score.get(p, 0.0) + d.probability * len(d.explains)
    p = max(score, key=lambda k: (score[k], k))
    closes = sorted({c.rule_id for c in failed if p in c.fields})
    f = flat.get(p)
    val = f"{f.value}{(' ' + f.unit) if f and f.unit else ''}" if f else "?"
    return Question(path=p, prompt=f"¿Es correcto {p} = {val}? Es la lectura que más incoherencias explicaría",
                    where=where(p), closes=closes)

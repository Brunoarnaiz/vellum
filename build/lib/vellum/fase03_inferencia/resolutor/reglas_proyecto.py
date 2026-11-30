"""Respuestas que valen para todo un proyecto, con guardarraíles para que las reglas no se contaminen.

Por defecto una respuesta vale **solo para ese plano** (``answer_scope = EQUIPMENT``). Una respuesta de proyecto
(«en este proyecto todas las bridas son WN RF») se convierte en regla solo si pasa estos guardarraíles:

1. **Solo convenciones.** Tipo de brida, cara, clase por defecto, ángulo de contacto de silletas, espesor de
   rejilla, ancho de escalera… (``questions.CONVENTIONS``). Nunca posiciones ni medidas de una pieza (elevación,
   orientación, TL-TL, diámetros): esas son de su plano y no se generalizan.
2. **Ámbito estrecho.** La regla nace en la capa ``project`` y para una clase de equipo (``equipment_class``), nunca en
   ``company``. Subirla a empresa es una decisión aparte, a mano.
3. **Evidencia suficiente.** Hace falta la misma respuesta en al menos ``MIN_EQUIPMENTS`` equipos distintos del
   proyecto y ninguna respuesta que la contradiga. Si alguna contradice, no hay regla: se sigue preguntando.
4. **Nace propuesta.** ``status = PROPOSED``: no se aplica hasta que la aprueba **otra persona** distinta de quien la
   propuso (``approve``).
5. **Backtest antes de aplicar.** Se oculta el dato en los equipos aprobados del proyecto que sí lo tienen leído y se
   mira si la regla lo acierta: acierto mínimo ``MIN_ACCURACY`` sobre al menos ``MIN_BACKTEST`` casos.
6. **Nunca pisa una lectura.** La regla solo rellena lo que el plano no dice, con grado C y aviso; lo leído siempre
   gana (es como funciona toda la capa).
7. **Se suspende sola.** Si después aparecen lecturas que la contradicen en ``SUSPEND_AFTER`` equipos, pasa a
   ``SUSPENDED`` (``check_contamination``) y deja de aplicarse hasta que alguien la revise.
8. **Trazable.** Guarda las preguntas de las que sale (``source_question_ids``), quién la propuso y quién la aprobó.
   Retirarla (``RETIRED``) obliga a recalcular los equipos que la usaron.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from typing import Any, Iterable

from vellum.fase03_inferencia.resolutor.preguntas import CONVENTIONS

MIN_EQUIPMENTS = 3
MIN_ACCURACY = 0.9
MIN_BACKTEST = 3
SUSPEND_AFTER = 2

# valor por defecto de em_to_b que una regla de proyecto puede sustituir: (tipo, parámetro) → regla por defecto
DEFAULT_RULE = {("NOZZLE", "flange_type"): "DEFAULT.FLANGE_WN@1", ("NOZZLE", "facing"): "DEFAULT.FACING_RF@1",
                ("NOZZLE", "rating_class"): "DEFAULT.RATING_150@1",
                ("SUPPORT", "contact_angle"): "DEFAULT.SADDLE_CONTACT_120@1",
                ("SUPPORT", "base_ring_thickness"): "DEFAULT.BASE_RING_THICKNESS@1",
                ("PLATFORM", "thickness"): "DEFAULT.PLATFORM_THICKNESS@1", ("LADDER", "width"): "DEFAULT.LADDER_WIDTH@1"}


class GuardrailError(ValueError):
    """Una regla que no pasa un guardarraíl."""


def _norm(v: Any) -> str:
    return str(v).strip().upper()


def rule_key(project_id: str, equipment_class: str, typ: str, prm: str) -> str:
    return f"PROJECT.{typ}_{prm.upper()}@1|project|{project_id}|{equipment_class}|{typ}.{prm}"


def src_id(key: str) -> str:
    """Cita de la regla en el JSON (src): chg:rule-<hash>, el mismo formato que un cambio del ingeniero."""
    return "chg:rule-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def propose(answers: Iterable[dict], *, project_id: str, proposed_by: str, now: Any) -> tuple[list[dict], list[dict]]:
    """answers: filas ANSWERED de review_questions con answer_scope = PROJECT, más ``equipment_class`` y
    ``param`` ((tipo, parámetro) de la convención). Devuelve (reglas propuestas, rechazos con su motivo)."""
    by: dict[tuple, list[dict]] = defaultdict(list)
    rejected = []
    for a in answers:
        if a.get("answer_scope") != "PROJECT":
            continue
        tp = tuple(a["param"])
        if tp not in CONVENTIONS:
            rejected.append({"question_id": a["question_id"], "reason": f"{tp[0]}.{tp[1]} es una medida de la pieza, "
                             "no una convención: vale solo para su plano"})
            continue
        by[(a["equipment_class"], tp)].append(a)
    rules = []
    for (cls, (typ, prm)), rows in by.items():
        values = {_norm(r["answer_value"]) for r in rows}
        eqs = {r["equipment_id"] for r in rows}
        key = rule_key(project_id, cls, typ, prm)
        if len(values) > 1:
            rejected.append({"rule_key": key, "reason": f"respuestas que no coinciden ({', '.join(sorted(values))}): "
                             "no se generaliza, se sigue preguntando en cada plano"})
            continue
        if len(eqs) < MIN_EQUIPMENTS:
            rejected.append({"rule_key": key, "reason": f"solo {len(eqs)} equipo(s) con esa respuesta; hacen falta "
                             f"{MIN_EQUIPMENTS} para proponer una regla"})
            continue
        rules.append({"rule_key": key, "rule_id": key.split("|", 1)[0], "scope": "project", "scope_id": project_id,
                      "equipment_class": cls, "param_key": f"{typ}.{prm}", "param_value": rows[0]["answer_value"],
                      "template": None, "origin": "ANSWER", "source_doc_id": None,
                      "source_text": "; ".join(sorted({r["question_text"] for r in rows}))[:500],
                      "source_question_ids": sorted(r["question_id"] for r in rows), "evidence_count": len(eqs),
                      "status": "PROPOSED", "proposed_by": proposed_by, "approved_by": None, "approved_at": None,
                      "backtest_accuracy": None, "backtest_n": None, "suspended_reason": None, "valid_from": None,
                      "updated_at": now})
    return rules, rejected


def backtest(rule: dict, approved_models: Iterable[dict]) -> tuple[float | None, int]:
    """Acierto de la regla sobre los equipos aprobados de su clase que sí tienen el dato leído."""
    typ, prm = rule["param_key"].split(".", 1)
    hits = n = 0
    for m in approved_models:
        if m["equipment"]["class"] != rule["equipment_class"]:
            continue
        for c in m["components"]:
            p = c["params"].get(prm)
            if c["type"] == typ and p is not None and p.get("b") in ("READ", "RECONCILED", "HUMAN"):
                n += 1
                hits += _norm(p["v"]) == _norm(rule["param_value"])
    return (hits / n if n else None), n


def approve(rule: dict, *, approver: str, approved_models: Iterable[dict], now: Any) -> dict:
    """PROPOSED → APPROVED, si pasa los guardarraíles 4 y 5. Lanza GuardrailError si no."""
    if rule["status"] != "PROPOSED":
        raise GuardrailError(f"solo se aprueba una regla PROPOSED (está {rule['status']})")
    if approver == rule.get("proposed_by"):
        raise GuardrailError("la aprueba otra persona distinta de quien la propuso")
    acc, n = backtest(rule, approved_models)
    if n < MIN_BACKTEST or acc is None or acc < MIN_ACCURACY:
        raise GuardrailError(f"backtest insuficiente: {n} casos, acierto {acc if acc is not None else '—'} "
                             f"(hace falta ≥ {MIN_BACKTEST} casos y ≥ {MIN_ACCURACY:.0%})")
    return {**rule, "status": "APPROVED", "approved_by": approver, "approved_at": now, "backtest_accuracy": acc,
            "backtest_n": n, "valid_from": now, "updated_at": now}


def check_contamination(rule: dict, models: Iterable[dict], *, now: Any) -> dict:
    """APPROVED → SUSPENDED si en SUSPEND_AFTER equipos el plano lee otra cosa (la regla dejó de describir el
    proyecto). Devuelve la regla (cambiada o no)."""
    if rule["status"] != "APPROVED":
        return rule
    typ, prm = rule["param_key"].split(".", 1)
    against = set()
    for m in models:
        if m["equipment"]["class"] != rule["equipment_class"]:
            continue
        for c in m["components"]:
            p = c["params"].get(prm)
            if c["type"] == typ and p is not None and p.get("b") in ("READ", "RECONCILED") \
                    and _norm(p["v"]) != _norm(rule["param_value"]):
                against.add(m["equipment"]["tag"])
    if len(against) >= SUSPEND_AFTER:
        return {**rule, "status": "SUSPENDED", "updated_at": now,
                "suspended_reason": f"lecturas que la contradicen en {len(against)} equipos: {', '.join(sorted(against))}"}
    return rule


def active_defaults(rules: Iterable[dict], *, project_id: str | None, equipment_class: str) -> dict[str, tuple]:
    """Reglas APPROVED de este proyecto y clase, como sustitutos de los valores por defecto del resolutor:
    {regla por defecto: (valor, rule_key)}."""
    out = {}
    for r in rules:
        if r.get("status") != "APPROVED" or r.get("scope") != "project" or r.get("scope_id") != project_id \
                or r.get("equipment_class") != equipment_class:
            continue
        typ, prm = r["param_key"].split(".", 1)
        d = DEFAULT_RULE.get((typ, prm))
        if d:
            v = r["param_value"]
            try:
                v = float(v) if typ != "NOZZLE" or prm == "rating_class" else v
            except (TypeError, ValueError):
                pass
            out[d] = (v, r["rule_key"])
    return out

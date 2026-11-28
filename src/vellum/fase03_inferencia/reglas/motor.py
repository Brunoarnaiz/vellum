"""Motor de la capa de inferencia: rellenar, derivar, comprobar, arbitrar y diagnosticar.

    rep, completed = infer(model)                        # todo, con el conocimiento base
    rep, completed = infer(model, params=params_from(["empresa.yaml", "proyecto.yaml"]),
                           notes=texto_de_notas_hdm, prev=modelo_rev1)

Garantías:

* **Nunca pisa un valor leído.** Solo rellena campos vacíos o los que tenían un valor por defecto sin regla.
* **Reproducible.** Mismas entradas, mismas reglas → mismo resultado (``inputs_hash`` en cada inferencia).
* **Explicable.** Cada valor lleva regla, capa, fuente, entradas y una explicación generada por plantilla.
* **Borrador.** Todo lo inferido nace ``borrador``; solo una persona lo valida.
"""
from __future__ import annotations

from typing import Any

from vellum.core.contrato import esquema as S
from vellum.core.contrato import unidades as U
from vellum.fase03_inferencia.validadores import validate_model
from vellum.fase03_inferencia.reglas import diagnostico as DG
from vellum.fase03_inferencia.reglas import notas as NT
from vellum.fase03_inferencia.reglas import revisiones as RV
from vellum.fase03_inferencia.reglas.base import GRADE_RELIABILITY, PRECEDENCE, Check, Context, Derived, Grade, Params, Proposal, Scope
from vellum.fase03_inferencia.reglas.registro import default_params, rules
from vellum.fase03_inferencia.reglas.informe import CheckItem, DerivedItem, FilledField, InferenceReport

_GRADE_ORDER = {Grade.A: 0, Grade.B: 1, Grade.C: 2, Grade.D: 3}
_SCOPE_RANK = {s: i for i, s in enumerate(PRECEDENCE)}


def _unread(f: S.Traced) -> bool:
    """Vacío, o con un valor por defecto del esquema que nadie leyó ni dedujo con regla. Lo que el plano marca como
    "no aplica" no se rellena: no falta, no existe (HOLD/TBD sin cifra sí se predice, y sigue marcado)."""
    if f.value_state == S.ValueState.NOT_APPLICABLE:
        return False
    return f.value is None or (f.method == S.Method.INFERRED and f.inference is None and f.confidence < 0.5)


def _si(value: float | None, unit: str | None) -> float | None:
    if value is None or not unit or U.dimension_of(unit) is None:
        return value
    return U.to_si(float(value), unit)


def _apply(model: S.EquipmentModel, ctx: Context, p: Proposal) -> FilledField | None:
    try:
        old = S.get_path(model, p.path)
    except (KeyError, AttributeError, IndexError, ValueError):
        return None
    if not isinstance(old, S.Traced) or not _unread(old):
        return None
    conf = p.confidence if p.confidence is not None else GRADE_RELIABILITY[p.grade] * ctx.conf(p.inputs)
    conf = round(min(0.99, max(0.05, conf)), 3)
    inf = S.Inference(grade=p.grade.value, rule_id=p.rule_id, scope=p.scope.value, source=p.source,
                      inputs=p.inputs, inputs_hash=ctx.inputs_hash(p.inputs), p05=_si(p.p05, p.unit),
                      p95=_si(p.p95, p.unit), alternatives=p.alternatives, explanation=p.explanation)
    # HOLD / TBD (cifra pendiente en el plano) no admiten valor (schema._check_value_state): la predicción no hereda
    # ese estado. Antes se copiaba y la construcción fallaba en silencio (except de abajo), así que esos campos nunca
    # se predecían y acababan en DEFAULT (BF-C-0003 rev1: las 52 orientaciones «TO BE DEFINED BY CLIENT»). Lo
    # provisional sigue en la procedencia (em_to_b: drawing_state). NOT_OBSERVED no se rellena aquí: queda para el
    # valor de referencia o la regla de proyecto aprobada (em_to_b.default), como hasta ahora.
    if old.value_state == S.ValueState.NOT_OBSERVED:
        return None
    state = None if old.value_state in (S.ValueState.HOLD, S.ValueState.TBD) else old.value_state
    kw: dict[str, Any] = dict(value=p.value, method=S.Method.INFERRED, confidence=conf, status=S.Status.DRAFT,
                              reason=p.explanation, inference=inf, value_state=state)
    if isinstance(old, S.Quantity):
        kw["unit"] = p.unit
    try:
        new = type(old)(**kw)
    except Exception:
        return None
    S.set_path(model, p.path, new)
    return FilledField(path=p.path, value=p.value, unit=p.unit, grade=p.grade.value, rule_id=p.rule_id,
                       scope=p.scope.value, source=p.source, inputs=p.inputs, explanation=p.explanation,
                       confidence=conf, p05=p.p05, p95=p.p95, alternatives=p.alternatives)


def _rank(p: Proposal) -> tuple[float, int]:
    """Grado y, a igualdad, la capa más específica. Lo leído en la otra revisión del mismo equipo (REV.*) va entre B y
    C: gana a un mínimo o a un prior (C/D) y no a una tabla, una norma o una cuenta exacta (A/B). Medido con los 20
    crudos reales ocultando el campo en una revisión: la herencia acierta el 91 % de las cotas (±50 mm) y el 100 % de
    las clases; la cota por servicio y la clase mínima P–T, que le ganaban por grado, el 66 % y el 75 %."""
    g = float(_GRADE_ORDER[p.grade])
    if p.rule_id.startswith("REV.") and g >= _GRADE_ORDER[Grade.C]:
        g = 1.5
    return (g, -_SCOPE_RANK[p.scope])


def _best(props: list[Proposal]) -> dict[str, Proposal]:
    """Por campo: el rango más fuerte (_rank); a igualdad, la primera (las reglas van antes que las propuestas
    externas)."""
    out: dict[str, Proposal] = {}
    for p in props:
        q = out.get(p.path)
        if q is None or _rank(p) < _rank(q):
            out[p.path] = p
    return out


def _check_item(c: Check) -> CheckItem:
    return CheckItem(rule_id=c.rule_id, ok=c.ok, fields=c.fields, message=c.message, scope=c.scope.value,
                     severity=c.severity, source=c.source, expected=c.expected, actual=c.actual,
                     hypothesis=c.hypothesis)


def run_checks(model: S.EquipmentModel, params: Params | None = None, include_validators: bool = True,
               prev: S.EquipmentModel | None = None) -> list[CheckItem]:
    params = params or default_params()
    ctx = Context(model, params)
    out: list[CheckItem] = []
    for _spec, fn in rules("check"):
        for c in fn(ctx) or ():
            out.append(_check_item(c))
    if include_validators:
        for v in validate_model(model).findings:
            if v.severity == "info":
                continue
            out.append(CheckItem(rule_id=f"VAL:{v.code}", ok=False, fields=v.fields, message=v.message,
                                 scope=Scope.PHYSICS.value, severity="error" if v.severity == "error" else "warning",
                                 expected=v.values.get("expected") or v.values.get("computed"),
                                 actual=v.values.get("declared") or v.values.get("actual")))
    if prev is not None:
        out += [_check_item(c) for c in RV.expected_deltas(prev, model)]
    return out


def _kpis(model: S.EquipmentModel, filled: list[FilledField]) -> dict[str, Any]:
    flat = {p: f for p, f in S.flatten(model).items() if not S.is_admin_path(p)}
    inferred = [f for f in flat.values() if f.inference is not None]
    read = [f for f in flat.values() if f.value is not None and f.method != S.Method.INFERRED]
    by_grade: dict[str, int] = {}
    by_scope: dict[str, int] = {}
    for f in inferred:
        by_grade[f.inference.grade] = by_grade.get(f.inference.grade, 0) + 1
        by_scope[f.inference.scope] = by_scope.get(f.inference.scope, 0) + 1
    return {"fields": len(flat), "read": len(read), "inferred": len(inferred), "filled_now": len(filled),
            "empty": sum(1 for f in flat.values() if f.value is None), "by_grade": by_grade, "by_scope": by_scope}


def infer(model: S.EquipmentModel, params: Params | None = None, *, notes: str | list[tuple[str, str]] | None = None,
          notes_scope: Scope = Scope.PROJECT, prev: S.EquipmentModel | None = None, fill: bool = True,
          check: bool = True, diagnose: bool = True, max_passes: int = 4,
          extra: list[Proposal] | None = None) -> tuple[InferenceReport, S.EquipmentModel]:
    """Devuelve (informe, modelo completado). El modelo de entrada no se modifica.

    ``extra``: propuestas que no salen del modelo sino de las lecturas cruzadas y de silver (vellum.fase03_inferencia.resolutor.huecos):
    entran en cada pasada como las de las reglas y compiten con ellas por grado (a igualdad gana la regla)."""
    params = (params or default_params()).copy()
    extracted = []
    if notes:
        items = [(None, notes)] if isinstance(notes, str) else notes
        for doc, text in items:
            res = NT.extract_rules(text, doc)
            res.to_params(params, notes_scope)
            extracted += [{"template": r.template, "title": r.title, "params": r.params, "text": r.text,
                           "doc": r.doc} for r in res.rules]
    m = model.model_copy(deep=True)
    rep = InferenceReport(tag=m.tag_value, rev=m.rev, extracted_rules=extracted)

    if fill:
        for _ in range(max_passes):
            ctx = Context(m, params)
            props: list[Proposal] = []
            for _spec, fn in rules("fill"):
                props += [p for p in (fn(ctx) or ()) if isinstance(p, Proposal)]
            if prev is not None:  # lo leído en la rev anterior gana a un prior genérico (misma capa D, más específica)
                props += RV.carry_forward(prev, m)
            if extra:
                props += extra
            applied = [x for x in (_apply(m, ctx, p) for p in _best(props).values()) if x is not None]
            rep.filled += applied
            if not applied:
                break

    ctx = Context(m, params)
    for _spec, fn in rules("derive"):
        for d in fn(ctx) or ():
            if isinstance(d, Derived):
                rep.derived.append(DerivedItem(key=d.key, value=d.value, unit=d.unit, grade=d.grade.value,
                                               rule_id=d.rule_id, scope=d.scope.value, source=d.source,
                                               inputs=d.inputs, explanation=d.explanation))

    if check:
        rep.checks = run_checks(m, params, prev=prev)
        if diagnose:
            flat = S.flatten(m)
            for path, f in flat.items():
                if f.conflicts and f.value is not None:
                    a = DG.arbitrate(m, path, lambda mm_: run_checks(mm_, params))
                    if a is not None:
                        rep.arbitrations.append(a)
            rep.diagnoses = DG.minimal_diagnoses(rep.failed, flat) if rep.failed else []
            rep.decidable = DG.is_decidable(rep.diagnoses) and all(a.decidable for a in rep.arbitrations)
            rep.question = DG.next_question(rep.failed, rep.diagnoses, rep.arbitrations, flat)

    rep.kpis = _kpis(m, rep.filled)
    return rep, m


def complete(model: S.EquipmentModel, params: Params | None = None, **kw: Any) -> S.EquipmentModel:
    """Solo el modelo completado (para generar el IFC con piezas de norma en vez de valores fijos)."""
    return infer(model, params, check=False, diagnose=False, **kw)[1]

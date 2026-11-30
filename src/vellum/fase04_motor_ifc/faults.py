"""Faults del equipo al compilar: lo que se marca en el IFC y decide si el IFC puede quedar validado.

Un fault es el objeto publicable que explica por qué un dato no está listo para producción. Se genera de forma
determinista a partir de:

* campos obligatorios vacíos (``falta``);
* validadores físicos y normativos (``incorrecto``);
* lecturas alternativas que discrepan entre documentos (``contradictorio``);
* valores puestos por la capa de inferencia o por la familia paramétrica, nunca leídos (``inferido``);
* confianza baja o ausencia de cita (``ilegible``).

Los modelos (``Fault``, ``FaultReport``…) y las constantes están en ``vellum.core.contrato.faults``. Los validadores
de ingeniería y las comprobaciones de las reglas son de la fase 03 y aquí **no se importan** (ninguna fase importa de
otra): quien encadena las fases los ejecuta y pasa sus resultados::

    detect_faults(model,
                  validacion=fase03_inferencia.validadores.validate_model(model),
                  comprobaciones=fase03_inferencia.reglas.run_checks(model, include_validators=False))

Sin ellos, el informe solo lleva lo que se ve en el propio JSON y en la geometría.

Viene de hack-tc03: ``detect_faults`` de ``ga2model/faults.py``.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from vellum.core.contrato import esquema as S
from vellum.core.contrato.faults import (_GRADE_SEVERITY, LOW_CONFIDENCE, REQUIRED_NOZZLE, REQUIRED_VESSEL, Fault,
                                         FaultKind, FaultReport, FaultSeverity, _fid)

from .geometria import build_assembly

# Medidas que dan la forma del IFC: inferidas sin respaldo del plano (grado D) no se publican
SHAPE_PATHS = frozenset({"shell.inside_diameter", "shell.outside_diameter", "shell.tangent_length"})


def detect_faults(model: S.EquipmentModel, *, validacion: Any = None,
                  comprobaciones: Iterable[Any] | None = None) -> FaultReport:
    """Informe de faults del equipo.

    ``validacion``: lo que devuelve ``validate_model`` de la fase 03 (se usa ``.findings``, cada uno con
    ``severity``, ``fields``, ``message``, ``code`` y ``values``). ``comprobaciones``: lo que devuelve ``run_checks``
    de la fase 03 sin validadores (cada una con ``ok``, ``severity``, ``fields``, ``message``, ``hypothesis``,
    ``rule_id``, ``expected``, ``actual`` y ``scope``)."""
    rep = FaultReport(tag=model.tag_value, rev=model.rev)
    flat = S.flatten(model)
    vessel = model.etype not in (S.EquipmentType.PUMP, S.EquipmentType.COMPRESSOR)

    def add(kind, sev, field, msg, rule, evidence=None, **values):
        rep.faults.append(Fault(id=_fid(kind, field, rule, msg), kind=kind, severity=sev, field=field, message=msg,
                                rule=rule, evidence=[e for e in (evidence or []) if e is not None], values=values))

    # falta
    if vessel:
        for path in REQUIRED_VESSEL:
            f = flat.get(path)
            if path == "shell.inside_diameter" and (f is None or f.value is None) and \
                    model.shell.outside_diameter.value is not None:
                continue
            if f is None or f.value is None:
                add(FaultKind.MISSING, FaultSeverity.BLOCKING, path, f"Falta {path}", "REQUIRED_FIELD")
        if len(model.nozzles) < 3:
            add(FaultKind.MISSING, FaultSeverity.MAJOR, "nozzles",
                f"Solo {len(model.nozzles)} boquillas (el MVP del reto pide al menos 3)", "MIN_NOZZLES")
    for n in model.nozzles:
        loc = n.location.value or S.NozzleLocation.SHELL
        for fld in REQUIRED_NOZZLE:
            if fld == "elevation" and loc != S.NozzleLocation.SHELL:
                continue
            if fld == "orientation" and loc != S.NozzleLocation.SHELL and n.radial_offset.value in (None, 0):
                continue
            if getattr(n, fld).value is None:
                add(FaultKind.MISSING, FaultSeverity.MAJOR, f"nozzles[{n.key}].{fld}",
                    f"{n.key}: falta {fld}", "REQUIRED_NOZZLE_FIELD", [n.mark.source])

    # incorrecto (validadores de la fase 03, ya ejecutados)
    for v in (validacion.findings if validacion is not None else []):
        if v.severity == "info":
            continue
        sev = FaultSeverity.BLOCKING if v.severity == "error" else FaultSeverity.MINOR
        ev = [flat[p].source for p in v.fields if p in flat and flat[p].source is not None]
        add(FaultKind.INCORRECT, sev, v.fields[0] if v.fields else None, v.message, f"VAL:{v.code}", ev, **v.values)

    # contradictorio, ilegible
    for path, f in flat.items():
        if f.value is None or S.is_admin_path(path):
            continue
        if f.conflicts:
            add(FaultKind.CONTRADICTORY, FaultSeverity.MAJOR, path,
                f"{path}: {len(f.conflicts)} lectura(s) distinta(s) en otros documentos", "RECONCILIATION",
                [f.source] + [c.source for c in f.conflicts])
        if f.method not in (S.Method.INFERRED, S.Method.COMPUTED, S.Method.MANUAL) and (
                f.source is None or not f.source.word_ids):
            add(FaultKind.ILLEGIBLE, FaultSeverity.MAJOR, path, f"{path}: valor sin cita al plano", "NO_CITATION")
        elif f.confidence < LOW_CONFIDENCE and f.method != S.Method.INFERRED:
            add(FaultKind.ILLEGIBLE, FaultSeverity.MINOR, path, f"{path}: confianza {f.confidence:.2f}",
                "LOW_CONFIDENCE", [f.source], confidence=f.confidence)

    # inferido por la capa de inferencia: con regla, capa y porqué; la severidad depende del grado. Una medida que da
    # la forma del equipo (diámetro, TL-TL) inferida por estadística (grado D) es bloqueante: el IFC queda en borrador
    # y la pregunta va al ingeniero. Mejor preguntar que publicar una forma inventada (cinco recipientes de planos reales
    # salían validados con el diámetro o el TL-TL inferidos y falsos, hasta 1300 donde el plano dice 2950).
    for path, f in flat.items():
        inf = f.inference
        if inf is None or f.value is None:
            continue
        val = f.value.value if hasattr(f.value, "value") else f.value
        # La herencia de la otra revisión (REV.CARRY_FORWARD) no bloquea: solo arrastra lo que allí se leyó (una medida
        # inferida no se hereda, ver core.contrato.capas.compat: el TL-TL calculado conserva la inferencia).
        forma = path in SHAPE_PATHS and inf.grade == "D" and not str(inf.rule_id).startswith("REV.CARRY_FORWARD")
        sev = FaultSeverity.BLOCKING if forma else _GRADE_SEVERITY.get(inf.grade, FaultSeverity.MAJOR)
        add(FaultKind.INFERRED, sev, path,
            f"{path} = {val}{(' ' + f.unit) if f.unit else ''} (grado {inf.grade}, {inf.scope}: {inf.explanation})"
            + (": da la forma del IFC y no sale del plano; hay que leerla o confirmarla" if forma else ""),
            f"INFER:{inf.rule_id}", [f.source], grade=inf.grade, scope=inf.scope, source=inf.source,
            confidence=f.confidence)

    # una medida de la forma puesta por defecto (sin regla ni lectura) tampoco se publica
    for path in sorted(SHAPE_PATHS):
        f = flat.get(path)
        if f is not None and f.value is not None and f.inference is None and f.method == S.Method.INFERRED:
            val = f.value.value if hasattr(f.value, "value") else f.value
            add(FaultKind.INFERRED, FaultSeverity.BLOCKING, path,
                f"{path} = {val}{(' ' + f.unit) if f.unit else ''} va por defecto: da la forma del IFC y no sale del "
                "plano; hay que leerla o confirmarla", "SHAPE_DEFAULT", [f.source])

    # incoherencias que detectan las reglas de la capa de inferencia (fase 03, ya ejecutadas sin validadores)
    for c in comprobaciones or []:
        if c.ok:
            continue
        kind = FaultKind.CONTRADICTORY if c.hypothesis and "errata" in c.hypothesis else FaultKind.INCORRECT
        ev = [flat[p].source for p in c.fields if p in flat and flat[p].source is not None]
        add(kind, FaultSeverity.MAJOR if c.severity == "error" else FaultSeverity.MINOR,
            c.fields[0] if c.fields else None, c.message + (f". {c.hypothesis}" if c.hypothesis else ""),
            f"INFER:{c.rule_id}", ev, expected=c.expected, actual=c.actual, scope=c.scope)

    # inferido (supuestos de la familia paramétrica)
    try:
        for a in build_assembly(model).assumptions:
            add(FaultKind.INFERRED, FaultSeverity.MINOR, a.path, f"{a.path} = {a.value} ({a.reason})",
                "PARAMETRIC_DEFAULT", value=a.value)
    except Exception as exc:  # el modelo no se puede construir: bloqueante
        add(FaultKind.INCORRECT, FaultSeverity.BLOCKING, None, f"No se puede construir la geometría: {exc}",
            "GEOMETRY_BUILD")
    return rep

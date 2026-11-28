"""Orquesta el resolutor: capa A → EquipmentModel → capa de inferencia → (juez) → capa B validada."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from vellum.core.contrato.capas import model_sha256, readings_sha256, validate_model
from vellum.fase03_inferencia.reglas import motor as ENG
from vellum.fase03_inferencia.reglas.base import Params
from vellum.fase03_inferencia.resolutor.a_to_em import Resolved, readings_to_em
from vellum.fase03_inferencia.resolutor.em_to_b import em_to_model

RESOLVER_VERSION = "res-fase03-1.0"
RULES_VERSION = "rules-1.0.0"
STD_TABLES_VERSION = "std-asme-1.0.0"


@dataclass
class ResolveResult:
    model: dict                       # capa B (ga2model.model/1.0)
    model_sha256: str
    errors: list[str]                 # validate_model: vacío = válido
    report: Any                       # InferenceReport de la capa
    resolved: Resolved                # intermedio (EquipmentModel + procedencia)
    judge: list[dict] = field(default_factory=list)  # veredictos del juez (vacío si no se ejecutó)
    questions: list[dict] = field(default_factory=list)  # preguntas mínimas (review_questions)
    review_status: str = "AUTO_APPROVED"  # triaje: AUTO_APPROVED · NEEDS_REVIEW
    hints: list[dict] = field(default_factory=list)  # comprobaciones con opciones cerradas

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def needs_review(self) -> bool:
        """Hay algo que un ingeniero o el cliente tienen que contestar (o el JSON no cumple el contrato)."""
        return bool(self.errors) or self.review_status == "NEEDS_REVIEW"

    @property
    def status(self) -> str:
        """Estado de extractions tras resolver (0201: EXTRACTED · INFERRED · SUPERSEDED)."""
        return "INFERRED"


def resolve(readings: dict, *, params: Params | None = None, notes: list[tuple[str, str]] | None = None,
            prev: Any = None, extraction_ids: list[str] | None = None, as_of: str | None = None,
            judge: Any = None, project_rules: list[dict] | None = None, project_id: str | None = None,
            max_questions: int | None = None, equipment: dict | None = None, other: dict | None = None,
            silver: Any = None, gaps: bool = True) -> ResolveResult:
    """readings: documento ``ga2model.readings/1.0``. notes: textos de notas extra (además de las leídas).
    prev: EquipmentModel de la revisión anterior (arrastre de lo leído). judge: objeto con ``review(model, report,
    readings) -> list[dict]`` (ver vellum.fase03_inferencia.juez); None = sin juez.
    equipment: fila de equipment (tipo de soporte y clase del maestro). other: JSON crudo de la otra revisión
    del mismo equipo (herencia en los dos sentidos). silver: ``SilverContext`` con las tablas de la ingesta
    (vellum.fase03_inferencia.resolutor.contexto_silver). gaps: propuestas de las lecturas cruzadas (vellum.fase03_inferencia.resolutor.huecos)."""
    res = readings_to_em(readings, equipment)
    all_notes = list(res.notes) + list(notes or [])
    as_of = as_of or dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    extra, warn = [], []
    if gaps:
        from vellum.fase03_inferencia.resolutor.huecos import proposals as gap_proposals
        props, warn = gap_proposals(readings, equipment, other, as_of=as_of,
                                    extraction_id=(extraction_ids or ["gaps"])[0])
        extra += props
    if silver is not None:
        added = silver.add_missing_nozzles(res.model, prev)
        if added:
            res.issues.append({"code": "VALIDATION_WARNING", "severity": "MAJOR", "component": None, "param": None,
                               "message": f"El extractor no leyó {len(added)} boquillas que sí están en la tabla de "
                                          f"boquillas de esta revisión: {', '.join(added[:30])}. Tamaño, clase y "
                                          "proyección salen de la tabla; cota y orientación, de la revisión anterior "
                                          "(grado D): revisar la extracción"})
        extra += silver.proposals(res.model, readings)
        res.issues += silver.issues(readings)
    rep, em = ENG.infer(res.model, params, notes=all_notes or None, prev=prev, extra=extra or None)
    inputs = {"extraction_ids": extraction_ids or [readings.get("job_id") or f"ex-{readings['tag']}-r{readings['rev']}"],
              "readings_sha256": readings_sha256(readings), "resolver_version": RESOLVER_VERSION,
              "rules_version": RULES_VERSION, "std_tables_version": STD_TABLES_VERSION,
              "as_of": as_of}
    model = em_to_model(em, res.prov, res.extras, res.frame, readings, inputs, project_rules=project_rules,
                        project_id=project_id, evidence=silver.evidence if silver is not None else None)
    hints = []
    for i in res.issues:  # las opciones de una comprobación van a su pregunta, no al JSON (el contrato no las admite)
        o, q = i.pop("_options", None), i.pop("_question", None)
        if o:
            hints.append({"component": i.get("component"), "param": i.get("param"), "options": o,
                          "question": q or i["message"]})
    model["issues"] = res.issues + model["issues"] + [
        {"code": "VALIDATION_WARNING", "severity": "INFO", "component": None, "param": None, "message": w}
        for w in warn]
    _check_issues(model, rep)
    verdicts: list[dict] = []
    if judge is not None:
        verdicts = judge.review(model, rep, readings)
        _apply_verdicts(model, verdicts, readings)
    model["issues"] = _dedupe(model["issues"])
    errs = validate_model(model, readings)
    from vellum.fase03_inferencia.resolutor.preguntas import MAX_ENGINEER, build_questions, triage
    qs = build_questions(model, readings, report=rep, verdicts=verdicts, hints=hints,
                         max_engineer=MAX_ENGINEER if max_questions is None else max_questions)
    if silver is not None:  # recorte de cada opción: la tesela de page_tiles que contiene su caja
        for q in qs:
            for o in q.get("options", []):
                o["source_tile_path"] = silver.tile_for(o.get("source_page_id"), o.get("source_bbox_pt"))
    return ResolveResult(model=model, model_sha256=model_sha256(model), errors=errs, report=rep, resolved=res,
                         judge=verdicts, questions=qs, review_status=triage(qs), hints=hints)


def _check_issues(model: dict, rep: Any) -> None:
    """Comprobaciones fallidas de la capa → avisos VALIDATION_*."""
    for c in getattr(rep, "checks", []) or []:
        if getattr(c, "passed", True):
            continue
        sev = {"error": "MAJOR", "warning": "MINOR"}.get(str(getattr(c, "severity", "warning")).lower(), "MINOR")
        model["issues"].append({"code": "VALIDATION_ERROR" if sev == "MAJOR" else "VALIDATION_WARNING",
                                "severity": sev, "component": None, "param": None,
                                "message": f"{c.rule_id}: {c.message}"})


def _apply_verdicts(model: dict, verdicts: list[dict], readings: dict) -> None:
    """El juez no escribe números: si elige otro candidato ya leído, ese pasa a ganar (y el de antes queda como
    alternativa); en los demás casos el valor no se toca. Su veredicto queda en ResolveResult.judge (el contrato no
    admite campos extra en los parámetros) y en extracted_fields.fields (judge_verdict, judge_reason)."""
    from vellum.core.contrato.capas import params_index
    idx = params_index(model)
    alert = {r["rid"] for r in readings.get("readings", []) if r.get("data_alert")}
    for v in verdicts:
        p = idx.get(v.get("target", ""))
        if p is None:
            continue
        cid, _, prm = v["target"].rpartition(".")
        comp = None if cid.startswith("attributes") else cid
        changed = False
        if v["verdict"] == "DISAGREE" and v.get("pick") is not None and p.get("alt"):
            pick = next((a for a in p["alt"] if a["v"] == v["pick"]), None)
            if pick is not None:
                old = {"v": p["v"], "src": p["src"], "conf": p["conf"]}
                p["alt"] = [a for a in p["alt"] if a is not pick] + [old]
                p["v"], p["src"], p["conf"] = pick["v"], pick["src"], pick["conf"]
                p["rule"] = "JUDGE.PICK_CANDIDATE@1"
                # como el contrato (validate_model): cuentan las lecturas del valor y las de las alternativas, que
                # siguen en el parámetro (el ganador de antes, si venía de una lectura con data_alert, queda en alt)
                if any(s in alert for s in p["src"] + [s for a in p["alt"] for s in a["src"]]):
                    p["data_alert"] = True
                else:
                    p.pop("data_alert", None)
                changed = True
        if v["verdict"] == "AGREE":
            continue  # segunda opinión conforme: va en el desglose, no hace falta un aviso
        msg = (f"Juez ({v.get('model')}): cambia a {p['v']} (otro valor ya leído). {v.get('reason', '')}" if changed
               else f"Juez: {v['verdict']}. {v.get('reason', '')}")
        model["issues"].append({"code": "CONFLICT" if changed else "LOW_CONFIDENCE", "severity": "MAJOR",
                                "component": comp, "param": prm, "message": msg[:500]})
    if any(p.get("data_alert") for p in idx.values()):
        flagged = {i.get("component") for i in model["issues"] if i["code"] == "DATA_ALERT"}
        for c in model["components"]:
            if c["id"] not in flagged and any(isinstance(x, dict) and x.get("data_alert") for x in c["params"].values()):
                model["issues"].append({"code": "DATA_ALERT", "severity": "MINOR", "component": c["id"], "param": None,
                                        "message": f"{c['id']}: datos no garantizados: verificar"})


def _dedupe(issues: list[dict]) -> list[dict]:
    seen, out = set(), []
    for i in issues:
        k = (i["code"], i.get("component"), i.get("param"), i["message"])
        if k not in seen:
            seen.add(k)
            out.append(i)
    return out

"""Resumen ejecutivo de cambios por revisión y por cartera (C3).

Determinista: todos los números salen de ``RevisionDelta`` y de
``reglas_impacto.yaml``. Un modelo de lenguaje puede, como mucho, redactar el
párrafo a partir de estos datos; los números se insertan por plantilla.

* Cambios agrupados por causa raíz y asignados a disciplinas (equipo,
  tuberías, civil, estructuras, instrumentación) con su severidad.
* Entregables afectados por disciplina.
* Horas de remodelado **del equipo** (2–4 h por revisión, cifra del enunciado del reto), con la
  regla que produce cada número y la etiqueta "ESTIMACIÓN".
* Coste y plazo solo si hay parámetros reales (tarifa, horas por día).
* Cambios con confianza baja: "pendiente de confirmar", no cuentan.

Viene de hack-tc03: ``ga2model/impact/summary.py``.
"""
from __future__ import annotations

import csv
import io
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from vellum.core.contrato import esquema as S
from .semantica import Change, RevisionDelta
from vellum.core.contrato.esquema import EquipmentModel, NozzleLocation, SupportType, mm

RULES_PATH = Path(__file__).with_name("reglas_impacto.yaml")
TR_RANGE_H = (1800, 10000)
ESTIMATE = "ESTIMACIÓN"


class Rules(BaseModel):
    version: str
    fuente_horas: str
    parametros: dict[str, Any]
    severidad: dict[str, int]
    disciplinas: dict[str, str]
    palabras_instrumento: list[str]
    reglas: dict[str, dict[str, Any]]

    @classmethod
    @lru_cache(maxsize=4)
    def load(cls, path: str | None = None) -> "Rules":
        return cls.model_validate(yaml.safe_load(Path(path or RULES_PATH).read_text(encoding="utf-8")))

    def with_params(self, **overrides: Any) -> "Rules":
        r = self.model_copy(deep=True)
        for k, v in overrides.items():
            if v is not None:
                r.parametros[k] = v
        return r

    def severity(self, points: int) -> str:
        if points >= self.severidad["alta"]:
            return "alta"
        if points >= self.severidad["media"]:
            return "media"
        return "baja" if points >= self.severidad["baja"] else "ninguna"


class Estimate(BaseModel):
    min: float
    central: float
    max: float
    unit: str
    rule: str
    label: str = ESTIMATE


class ChangeImpact(BaseModel):
    change_id: str
    message: str
    change_type: str
    rule: str
    status: str
    derived_count: int = 0
    disciplines: dict[str, list[str]] = Field(default_factory=dict)  # disciplina -> entregables
    points: dict[str, int] = Field(default_factory=dict)
    conditions: dict[str, bool] = Field(default_factory=dict)
    evidence: dict[str, Any] = Field(default_factory=dict)


class DisciplineImpact(BaseModel):
    key: str
    name: str
    points: int
    severity: str
    deliverables: list[str]
    changes: list[str]


class ExecutiveSummary(BaseModel):
    tag: str
    rev_a: str
    rev_b: str
    rules_version: str
    headline: str
    n_root_causes: int
    n_changes_total: int
    n_pending: int
    n_administrative: int
    mean_confidence: float | None
    disciplines: list[DisciplineImpact]
    items: list[ChangeImpact]
    pending: list[str]
    hours_equipment: Estimate | None
    review_minutes_ga2model: float | None
    cost: Estimate | None = None
    schedule_days: Estimate | None = None
    assumptions: list[str] = Field(default_factory=list)

    def to_markdown(self) -> str:
        L = [f"## Resumen ejecutivo — {self.tag} rev {self.rev_a} → rev {self.rev_b}", "", f"**{self.headline}**", ""]
        if self.disciplines:
            L += ["| Disciplina | Severidad | Puntos | Entregables afectados |", "|---|---|---:|---|"]
            for d in self.disciplines:
                L.append(f"| {d.name} | {d.severity} | {d.points} | {', '.join(d.deliverables)} |")
            L.append("")
        L.append("### Cambios")
        for it in self.items:
            disc = ", ".join(f"{k}" for k in it.disciplines)
            L.append(f"- {it.message} — *{disc}* · regla «{it.rule}»")
        if self.pending:
            L += ["", "### Pendiente de confirmar (no cuenta en la severidad)"] + [f"- {p}" for p in self.pending]
        if self.hours_equipment:
            h = self.hours_equipment
            L += ["", f"### Horas de remodelado del equipo — {h.label}",
                  f"{h.min:g}–{h.max:g} h (central {h.central:g} h). Regla: {h.rule}"]
        if self.review_minutes_ga2model is not None:
            L.append(f"Con Vellum: revisión humana de los cambios {self.review_minutes_ga2model:g} min (medido).")
        if self.cost:
            L.append(f"Coste ({self.cost.label}): {self.cost.min:,.0f}–{self.cost.max:,.0f} €. Regla: {self.cost.rule}")
        else:
            L.append("Coste y plazo: no se muestran sin la tarifa y las horas por día de la empresa (reglas_impacto.yaml).")
        if self.assumptions:
            L += ["", "### Supuestos"] + [f"- {a}" for a in self.assumptions]
        return "\n".join(L)

    def to_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), ensure_ascii=False, indent=2)

    def to_csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["tag", "rev_a", "rev_b", "cambio", "tipo", "estado", "disciplina", "entregables", "puntos",
                    "regla", "derivados"])
        for it in self.items:
            for disc, deliv in it.disciplines.items():
                w.writerow([self.tag, self.rev_a, self.rev_b, it.message, it.change_type, it.status, disc,
                            " | ".join(deliv), it.points.get(disc, 0), it.rule, it.derived_count])
        return buf.getvalue()


# --------------------------------------------------------------------------
# Condiciones de las reglas
# --------------------------------------------------------------------------
def _nozzle(model: EquipmentModel, c: Change) -> S.Nozzle | None:
    if c.element.startswith("NOZZLE:"):
        return model.nozzle(c.element.split(":", 1)[1])
    return None


def _cond(name: str, c: Change, model_a: EquipmentModel | None, model_b: EquipmentModel, rules: Rules) -> bool:
    n = _nozzle(model_b, c) or (_nozzle(model_a, c) if model_a is not None else None)
    if name == "servicio_instrumento":
        if n is None:
            return False
        txt = f"{n.key} {n.service.value or ''}".upper()
        return any(w in txt.replace("-", " ").split() or (len(w) > 3 and w in txt) or txt.startswith(w)
                   for w in rules.palabras_instrumento)
    if name == "cerca_de_plataforma":
        if n is None or n.elevation.value is None or not model_b.platforms:
            return False
        lim = float(rules.parametros.get("distancia_plataforma_mm", 1000))
        e = mm(n.elevation)
        before = c.before if isinstance(c.before, (int, float)) and c.field == "elevation" else e
        return any(p.elevation.value is not None and min(abs(e - mm(p.elevation)), abs(before - mm(p.elevation)))
                   <= lim for p in model_b.platforms)
    if name == "boquillas_en_fondo":
        loc = NozzleLocation.TOP_HEAD if c.element == "TOP_HEAD" else NozzleLocation.BOTTOM_HEAD
        return any(x.location.value in (loc, NozzleLocation.ROOF) for x in model_b.nozzles)
    if name == "peso_supera_umbral":
        return c.delta_pct is not None and abs(c.delta_pct) >= float(rules.parametros.get("umbral_peso_civil_pct", 5))
    if name == "apoya_en_estructura":
        return model_b.support.type.value in (SupportType.LEGS, SupportType.LUGS)
    return True


def _impact(c: Change, model_a: EquipmentModel | None, model_b: EquipmentModel, rules: Rules) -> ChangeImpact:
    rule = rules.reglas.get(c.change_type) or rules.reglas["_otros"]
    conds = rule.get("condiciones", {})
    points, discs, cstate = {}, {}, {}
    for disc, pts in rule.get("puntos", {}).items():
        ok = True
        if disc in conds:
            ok = _cond(conds[disc], c, model_a, model_b, rules)
            cstate[conds[disc]] = ok
        if ok:
            points[disc] = int(pts)
            discs[disc] = list(rule.get("entregables", {}).get(disc, []))
    ev = {"source_a": c.source_a.model_dump() if c.source_a else None,
          "source_b": c.source_b.model_dump() if c.source_b else None}
    return ChangeImpact(change_id=c.id, message=c.message, change_type=c.change_type, rule=rule.get("nombre", ""),
                        status=c.status, derived_count=len(c.flat()) - 1, disciplines=discs, points=points,
                        conditions=cstate, evidence=ev)


def hours_per_revision(rules: Rules, has_changes: bool = True) -> Estimate | None:
    if not has_changes:
        return None
    h = rules.parametros["horas_por_revision"]
    return Estimate(min=h["min"], central=h["central"], max=h["max"], unit="h",
                    rule="remodelado manual del equipo por revisión (2–4 h, cifra del enunciado del reto); "
                         "no incluye el retrabajo de otras disciplinas")


def summarize(delta: RevisionDelta, model_b: EquipmentModel, model_a: EquipmentModel | None = None,
              rules: Rules | None = None, **params: Any) -> ExecutiveSummary:
    rules = (rules or Rules.load()).with_params(**params)
    items = [_impact(c, model_a, model_b, rules) for c in delta.changes]
    for c, it in zip(delta.changes, items):
        c.disciplines = list(it.disciplines)
        for d in c.derived:
            d.disciplines = list(it.disciplines)
    agg: dict[str, dict[str, Any]] = {}
    for it in items:
        for disc, deliv in it.disciplines.items():
            a = agg.setdefault(disc, {"points": 0, "deliv": [], "changes": []})
            a["points"] += it.points.get(disc, 0)
            a["deliv"] += [x for x in deliv if x not in a["deliv"]]
            a["changes"].append(it.message)
    order = list(rules.disciplinas)
    disciplines = [DisciplineImpact(key=k, name=rules.disciplinas.get(k, k), points=v["points"],
                                    severity=rules.severity(v["points"]), deliverables=v["deliv"], changes=v["changes"])
                   for k, v in sorted(agg.items(), key=lambda kv: (-kv[1]["points"], order.index(kv[0])
                                                                    if kv[0] in order else 99))]
    confs = [x for c in delta.all_changes() for x in (c.confidence_a, c.confidence_b) if x is not None]
    hours = hours_per_revision(rules, bool(delta.changes))
    review = rules.parametros.get("minutos_revision_ga2model")
    cost = None
    if hours and rules.parametros.get("tarifa_eur_h"):
        t = float(rules.parametros["tarifa_eur_h"])
        cost = Estimate(min=hours.min * t, central=hours.central * t, max=hours.max * t, unit="EUR",
                        rule=f"horas de remodelado × tarifa {t:g} €/h (dato de la empresa)")
    sched = None
    if hours and rules.parametros.get("horas_por_dia"):
        hd = float(rules.parametros["horas_por_dia"])
        sched = Estimate(min=hours.min / hd, central=hours.central / hd, max=hours.max / hd, unit="días",
                         rule=f"horas de remodelado / {hd:g} h por día (dato de la empresa)")
    sev_txt = ", ".join(f"{d.name} ({d.severity})" for d in disciplines) or "ninguna"
    if delta.changes:
        hl = (f"{len(delta.changes)} cambio(s) de ingeniería por causa raíz ({len(delta.all_changes())} con derivados). "
              f"Disciplinas: {sev_txt}. Remodelado del equipo: {hours.min:g}–{hours.max:g} h ({ESTIMATE}).")
    else:
        hl = "Sin cambios de ingeniería confirmados entre revisiones."
    if delta.pending:
        hl += f" {len(delta.pending)} cambio(s) pendientes de confirmar."
    return ExecutiveSummary(
        tag=delta.tag, rev_a=delta.rev_a, rev_b=delta.rev_b, rules_version=rules.version, headline=hl,
        n_root_causes=len(delta.changes), n_changes_total=len(delta.all_changes()), n_pending=len(delta.pending),
        n_administrative=len(delta.administrative), mean_confidence=(sum(confs) / len(confs)) if confs else None,
        disciplines=disciplines, items=items, pending=[c.message for c in delta.pending], hours_equipment=hours,
        review_minutes_ga2model=review, cost=cost, schedule_days=sched,
        assumptions=[rules.fuente_horas.strip(),
                     "Los puntos de complejidad ordenan la severidad por disciplina; no se convierten en horas.",
                     f"Reglas «reglas_impacto.yaml» versión {rules.version}."])


# --------------------------------------------------------------------------
# Cartera y proyección de proyecto
# --------------------------------------------------------------------------
class PortfolioSummary(BaseModel):
    revisions: int
    revisions_with_changes: int
    hours_pending: Estimate | None
    disciplines: dict[str, dict[str, Any]]
    project_projection: Estimate
    tr_range_h: tuple[int, int] = TR_RANGE_H
    sensitivity: list[dict[str, Any]]
    label: str = ESTIMATE


def project_projection(rules: Rules | None = None, **params: Any) -> Estimate:
    r = (rules or Rules.load()).with_params(**params)
    p = r.parametros
    n, rv, h = p["equipos_proyecto"], p["revisiones_por_equipo"], p["horas_por_revision"]
    return Estimate(min=n["min"] * rv["min"] * h["min"], central=n["central"] * rv["central"] * h["central"],
                    max=n["max"] * rv["max"] * h["max"], unit="h",
                    rule="equipos × revisiones × horas de remodelado por revisión (rango del enunciado del reto: 1.800–10.000 h)")


def sensitivity(rules: Rules | None = None) -> list[dict[str, Any]]:
    """Efecto de cada parámetro (de su mínimo a su máximo) sobre la proyección central."""
    r = rules or Rules.load()
    base = project_projection(r).central
    out = []
    for k in ("equipos_proyecto", "revisiones_por_equipo", "horas_por_revision"):
        rng = r.parametros[k]
        lo = project_projection(r, **{k: {**rng, "central": rng["min"]}}).central
        hi = project_projection(r, **{k: {**rng, "central": rng["max"]}}).central
        out.append({"parametro": k, "central_h": base, "con_minimo_h": lo, "con_maximo_h": hi,
                    "rango_h": hi - lo})
    return sorted(out, key=lambda x: -x["rango_h"])


def portfolio(summaries: list[ExecutiveSummary], rules: Rules | None = None, **params: Any) -> PortfolioSummary:
    r = (rules or Rules.load()).with_params(**params)
    withc = [s for s in summaries if s.hours_equipment]
    h = r.parametros["horas_por_revision"]
    hours = Estimate(min=h["min"] * len(withc), central=h["central"] * len(withc), max=h["max"] * len(withc),
                     unit="h", rule=f"{len(withc)} revisiones con cambios × 2–4 h") if withc else None
    disc: dict[str, dict[str, Any]] = {}
    for s in summaries:
        for d in s.disciplines:
            a = disc.setdefault(d.key, {"name": d.name, "points": 0, "revisions": 0, "max_severity": "ninguna"})
            a["points"] += d.points
            a["revisions"] += 1
            rank = ["ninguna", "baja", "media", "alta"]
            if rank.index(d.severity) > rank.index(a["max_severity"]):
                a["max_severity"] = d.severity
    return PortfolioSummary(revisions=len(summaries), revisions_with_changes=len(withc), hours_pending=hours,
                            disciplines=disc, project_projection=project_projection(r), sensitivity=sensitivity(r))


def export_one_page_pdf(summary: ExecutiveSummary, path: str | Path) -> Path:
    """PDF de una página (PyMuPDF) con el resumen ejecutivo."""
    import pymupdf as fitz      # el nombre fitz está obsoleto en PyMuPDF; la fase 01 ya usa pymupdf

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    navy = (0.05, 0.15, 0.32)
    page.draw_rect(fitz.Rect(0, 0, 595, 60), color=navy, fill=navy)
    page.insert_text((30, 38), f"Vellum - {summary.tag}  rev {summary.rev_a} -> {summary.rev_b}", fontsize=16,
                     color=(1, 1, 1))
    body = summary.to_markdown().replace("**", "").replace("## ", "").replace("### ", "").replace("→", "->").replace("−", "-")
    rect = fitz.Rect(30, 75, 565, 820)
    page.insert_textbox(rect, body, fontsize=8.5, fontname="helv")
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out

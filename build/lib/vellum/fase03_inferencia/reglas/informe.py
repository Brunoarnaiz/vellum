"""Informe de la capa de inferencia (contrato para agentes: ``contracts/esquemas/inference_report.schema.json``)."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class FilledField(BaseModel):
    path: str
    value: Any
    unit: str | None = None
    grade: str
    rule_id: str
    scope: str
    source: str | None = None
    inputs: list[str] = Field(default_factory=list)
    explanation: str = ""
    confidence: float
    p05: float | None = None
    p95: float | None = None
    alternatives: dict[str, float] = Field(default_factory=dict)


class DerivedItem(BaseModel):
    key: str
    value: Any = None
    unit: str | None = None
    grade: str
    rule_id: str
    scope: str
    source: str | None = None
    inputs: list[str] = Field(default_factory=list)
    explanation: str = ""


class CheckItem(BaseModel):
    rule_id: str
    ok: bool
    fields: list[str]
    message: str
    scope: str
    severity: str
    source: str | None = None
    expected: Any = None
    actual: Any = None
    hypothesis: str | None = None


class Candidate(BaseModel):
    value: Any
    source: str | None = None
    failed_checks: list[str] = Field(default_factory=list)


class Arbitration(BaseModel):
    """Varias lecturas del mismo campo: cuál deja el modelo coherente."""

    path: str
    candidates: list[Candidate]
    winner: Any = None
    decidable: bool = False
    explanation: str = ""


class Diagnosis(BaseModel):
    """Conjunto mínimo de lecturas que, si estuvieran mal, explicarían todas las incoherencias."""

    fields: list[str]
    probability: float
    explains: list[str]


class Question(BaseModel):
    path: str
    prompt: str
    where: str | None = None
    closes: list[str] = Field(default_factory=list)


class InferenceReport(BaseModel):
    tag: str
    rev: str
    filled: list[FilledField] = Field(default_factory=list)
    derived: list[DerivedItem] = Field(default_factory=list)
    checks: list[CheckItem] = Field(default_factory=list)
    arbitrations: list[Arbitration] = Field(default_factory=list)
    diagnoses: list[Diagnosis] = Field(default_factory=list)
    decidable: bool = True
    question: Question | None = None
    extracted_rules: list[dict[str, Any]] = Field(default_factory=list)
    kpis: dict[str, Any] = Field(default_factory=dict)

    @property
    def failed(self) -> list[CheckItem]:
        return [c for c in self.checks if not c.ok]

    def to_markdown(self) -> str:
        k = self.kpis
        out = [f"### Inferencia — {self.tag} rev {self.rev}", "",
               f"Campos con valor: {k.get('read', 0)} leídos + {k.get('inferred', 0)} inferidos "
               f"({', '.join(f'{g} {n}' for g, n in sorted(k.get('by_grade', {}).items()))}); "
               f"{k.get('empty', 0)} vacíos. Comprobaciones: {len(self.checks)} ({len(self.failed)} no se cumplen).",
               ""]
        if self.filled:
            out += ["#### Valores inferidos", "", "| Campo | Valor | Grado | Capa | Porqué |", "|---|---|---|---|---|"]
            for f in self.filled:
                v = f"{f.value}{(' ' + f.unit) if f.unit else ''}"
                out.append(f"| `{f.path}` | {v} | {f.grade} | {f.scope} | {f.explanation} |")
            out.append("")
        if self.derived:
            out += ["#### Datos derivados (sin campo en el esquema)", "", "| Dato | Valor | Grado | Porqué |",
                    "|---|---|---|---|"]
            for d in self.derived:
                v = "—" if d.value is None else f"{d.value}{(' ' + d.unit) if d.unit else ''}"
                out.append(f"| `{d.key}` | {v} | {d.grade} | {d.explanation} |")
            out.append("")
        if self.failed:
            out += ["#### Incoherencias", "", "| Regla | Mensaje | Hipótesis |", "|---|---|---|"]
            for c in self.failed:
                out.append(f"| {c.rule_id} | {c.message} | {c.hypothesis or ''} |")
            out.append("")
        for a in self.arbitrations:
            out.append(f"- **Arbitraje `{a.path}`:** {a.explanation}")
        if self.diagnoses:
            out += ["", "#### Diagnóstico (lecturas sospechosas)", ""]
            for d in self.diagnoses[:5]:
                out.append(f"- {', '.join(f'`{x}`' for x in d.fields)}: {100 * d.probability:.0f} % "
                           f"(explica {len(d.explains)})")
            if not self.decidable:
                out.append("- No decidible con los datos actuales: hace falta la pregunta.")
        if self.question:
            q = self.question
            out += ["", f"**Pregunta mínima:** {q.prompt}" + (f" ({q.where})" if q.where else "")
                    + f" — cierra {len(q.closes)} incoherencia(s)."]
        return "\n".join(out)

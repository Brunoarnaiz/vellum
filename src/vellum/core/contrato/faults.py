"""Faults: datos que faltan, son incorrectos, se contradicen, se infirieron o no se leen bien.

Un fault es el objeto publicable que explica por qué un dato no está listo para producción:

* campos obligatorios vacíos (``falta``);
* validadores físicos y normativos (``incorrecto``);
* lecturas alternativas que discrepan entre documentos (``contradictorio``);
* valores rellenados por la familia paramétrica, nunca leídos (``inferido``);
* confianza baja o ausencia de cita (``ilegible``).

El agente validador solo puede añadir una ``propuesta`` con su cita; no cambia el estado ni el dato.

Aquí van solo los modelos y las constantes que comparten las fases. ``detect_faults`` necesita los validadores y las
comprobaciones de la fase 03 y la geometría paramétrica de la fase 04, y ninguna fase importa de otra: vive en la
fase 04 y recibe lo de la fase 03 ya calculado (lo encadena el orquestador).

Viene de hack-tc03: ``ga2model/faults.py`` (sin ``detect_faults``).
"""
from __future__ import annotations

import hashlib
import json
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from vellum.core.contrato import esquema as S


class FaultKind(str, Enum):
    MISSING = "falta"
    INCORRECT = "incorrecto"
    CONTRADICTORY = "contradictorio"
    INFERRED = "inferido"
    ILLEGIBLE = "ilegible"


class FaultSeverity(str, Enum):
    BLOCKING = "bloqueante"  # impide publicar el IFC como aprobado
    MAJOR = "mayor"
    MINOR = "menor"


class FaultStatus(str, Enum):
    OPEN = "abierto"
    ACCEPTED = "aceptado"
    DISMISSED = "descartado"


class Fault(BaseModel):
    id: str
    kind: FaultKind
    severity: FaultSeverity
    field: str | None = None  # ruta JSON (nozzles[N3].elevation)
    message: str
    rule: str  # regla o validador que lo detectó
    evidence: list[S.Source] = Field(default_factory=list)
    values: dict[str, Any] = Field(default_factory=dict)
    proposal: str | None = None  # propuesta del agente validador, siempre con cita
    status: FaultStatus = FaultStatus.OPEN


class FaultReport(BaseModel):
    tag: str
    rev: str
    faults: list[Fault] = Field(default_factory=list)

    @property
    def blocking(self) -> list[Fault]:
        return [f for f in self.faults if f.severity == FaultSeverity.BLOCKING and f.status == FaultStatus.OPEN]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for f in self.faults:
            out[f.kind.value] = out.get(f.kind.value, 0) + 1
        return out

    def to_markdown(self) -> str:
        lines = [f"### Faults — {self.tag} rev {self.rev}", "",
                 f"{len(self.faults)} faults ({len(self.blocking)} bloqueantes): "
                 + ", ".join(f"{k} {v}" for k, v in sorted(self.counts().items())), "",
                 "| Tipo | Severidad | Campo | Mensaje | Regla | Evidencia |", "|---|---|---|---|---|---|"]
        for f in self.faults:
            ev = "; ".join(f"{e.doc} p.{e.page}" for e in f.evidence) or "—"
            lines.append(f"| {f.kind.value} | {f.severity.value} | `{f.field or ''}` | {f.message} | {f.rule} | {ev} |")
        return "\n".join(lines)


# Campos sin los que no se puede construir un IFC fiel (CAP-02 del reto: dimensiones, tag, soporte, boquillas)
REQUIRED_VESSEL = ("tag", "shell.inside_diameter", "shell.tangent_length", "bottom_head.type", "top_head.type",
                   "support.type")
REQUIRED_NOZZLE = ("size", "rating", "elevation", "orientation", "projection")
LOW_CONFIDENCE = 0.6


def _fid(*parts: Any) -> str:
    return hashlib.sha1(json.dumps(parts, default=str).encode()).hexdigest()[:12]


_GRADE_SEVERITY = {"A": FaultSeverity.MINOR, "B": FaultSeverity.MINOR, "C": FaultSeverity.MAJOR,
                   "D": FaultSeverity.MAJOR}

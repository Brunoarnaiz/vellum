"""Vocabulario de etiquetas, umbrales, evidencia de un documento y propuesta de etiqueta."""

from __future__ import annotations

import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import datetime

_NS = uuid.UUID("6f6c0d3e-3c55-4b3e-9a51-2a2d6a0f7c11")

CLASSIFIER_VERSION = "rules-v1"
LLM_PROMPT_VERSION = "haiku-prompt-v1"
AUTO_OK_MIN = 0.80               # confianza mínima de familia y clase para no pasar por revisión
DISSENT_MIN = 0.50               # una fuente que discrepa con al menos esta confianza rompe el acuerdo
LLM_CONF_CAP = 0.85              # el LLM nunca da más de esto
LLM_UNVERIFIED_CAP = 0.40        # confianza máxima de una propuesta del LLM cuya cita no está en la evidencia
DIGEST_MAX_CHARS = 14000         # tamaño máximo del resumen de evidencia que lee el LLM
THUMB_MAX_PX = 1568              # lado máximo de la miniatura que ve el LLM

EQUIPMENT_LABELS = ("FAMILY", "EQUIPMENT_CLASS", "SUPPORT_TYPE", "UNIT_SYSTEM", "DESIGN_CODE", "FLANGE_STANDARD")
PROFILE_LABELS = ("FAMILY", "EQUIPMENT_CLASS")            # deciden el perfil: labels_confidence es su mínimo
AGREE_LABELS = ("FAMILY", "EQUIPMENT_CLASS", "SUPPORT_TYPE")  # signals_agree se mide en estas
VOCAB = {
    "FAMILY": ["STATIC", "ROTATING", "STRUCTURE", "UNKNOWN"],
    "EQUIPMENT_CLASS": ["VERTICAL_VESSEL", "HORIZONTAL_VESSEL", "COLUMN", "TANK", "PUMP", "COMPRESSOR", "TURBINE",
                        "UNKNOWN"],
    "SUPPORT_TYPE": ["SKIRT", "LEGS", "SADDLES", "FLAT_BOTTOM_ANCHORED", "BASEPLATE_SKID", "UNKNOWN"],
    "UNIT_SYSTEM": ["METRIC", "IMPERIAL", "MIXED", "UNKNOWN"],
    "DESIGN_CODE": ["ASME_VIII", "EN_13445", "API_650", "API_610", "API_617", "OTHER", "UNKNOWN"],
    "FLANGE_STANDARD": ["ASME_B16_5", "EN_1092_1", "UNKNOWN"],
    "DRAWN_AXIS": ["AXIS_VERTICAL", "AXIS_HORIZONTAL", "UNKNOWN"],
}
CLASS_FAMILY = {"VERTICAL_VESSEL": "STATIC", "HORIZONTAL_VESSEL": "STATIC", "COLUMN": "STATIC", "TANK": "STATIC",
                "PUMP": "ROTATING", "COMPRESSOR": "ROTATING", "TURBINE": "ROTATING"}
EQUIPMENT_COLUMN = {"FAMILY": "family", "EQUIPMENT_CLASS": "equipment_class", "SUPPORT_TYPE": "support_type",
                    "UNIT_SYSTEM": "unit_system", "DESIGN_CODE": "design_code", "FLANGE_STANDARD": "flange_standard"}
HUMAN_STATUSES = ("CONFIRMED", "OVERRIDDEN")


# ---------------------------------------------------------------- evidencia

@dataclass
class Line:
    doc_id: str
    page_id: str | None
    text: str
    bbox: tuple[float, float, float, float] | None = None
    unit: str | None = None


@dataclass
class DocEvidence:
    doc: dict
    pages: list[dict] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    tables: list[dict] = field(default_factory=list)
    regions: list[dict] = field(default_factory=list)

    @property
    def doc_id(self) -> str:
        return self.doc["doc_id"]

    @property
    def doc_type(self) -> str:
        return self.doc.get("doc_type_hint") or "OTHER"

    def all_lines(self) -> list[Line]:
        """Fragmentos más títulos de zona y celdas de tabla (que también son texto del plano)."""
        out = list(self.lines)
        for r in self.regions:
            if r.get("title_text"):
                out.append(Line(self.doc_id, r.get("page_id"), r["title_text"], r.get("bbox")))
        return out


@dataclass
class Proposal:
    scope: str                      # DOCUMENT · EQUIPMENT
    label: str
    value: str
    source: str                     # FILENAME · TAG · FOLDER · TEXT_RULES · LLM · HUMAN
    confidence: float
    equipment_id: str | None = None
    doc_id: str | None = None
    evidence_text: str | None = None
    evidence_page_id: str | None = None
    evidence_bbox: tuple | None = None
    classifier_version: str = CLASSIFIER_VERSION
    model: str | None = None
    is_applied: bool = False
    created_by: str | None = None

    @property
    def classification_id(self) -> str:
        key = "|".join(str(x) for x in (self.scope, self.doc_id, self.equipment_id, self.label, self.value, self.source,
                                        self.classifier_version, self.model, self.evidence_text, self.evidence_page_id,
                                        self.created_by if self.source == "HUMAN" else ""))
        return str(uuid.uuid5(_NS, "classification:" + key))

    def row(self, now: datetime) -> dict:
        b = self.evidence_bbox
        return {
            "classification_id": self.classification_id, "scope": self.scope, "doc_id": self.doc_id,
            "equipment_id": self.equipment_id, "label": self.label, "value": self.value, "source": self.source,
            "confidence": round(float(self.confidence), 3), "evidence_text": (self.evidence_text or None) and self.evidence_text[:500],
            "evidence_page_id": self.evidence_page_id,
            "evidence_bbox_pt": {"x0": b[0], "y0": b[1], "x1": b[2], "y1": b[3]} if b else None,
            "classifier_version": self.classifier_version, "model": self.model, "is_applied": self.is_applied,
            "created_at": now,
        }


def norm(s: str) -> str:
    """Mayúsculas sin tildes y con los espacios colapsados: así casan FALDÓN y FALDON."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s.upper()).strip()

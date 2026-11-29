"""Vocabulario versionado del extractor (``fase02_extraccion/vocabulario.yaml``): cabeceras, notaciones, tipos y etiquetas
en todos los idiomas dados de alta, compilados a expresiones regulares. Su versión entra en la del extractor.

Parte de ``vellum.fase02_extraccion.determinista`` (viene de ``extract/deterministic.py``)."""
from __future__ import annotations

import re
from pathlib import Path

import yaml


# ------------------------------------------------------------------ vocabulario (fase02_extraccion/vocabulario.yaml)
VOCAB_FILE = Path(__file__).resolve().parents[1] / "vocabulario.yaml"


def _alt(pats: list[str]) -> str:
    return "|".join(f"(?:{p})" for p in pats)


def load_vocab(path: Path | None = None) -> dict:
    """Vocabulario versionado: cabeceras, notaciones, tipos y etiquetas en todos los idiomas que se hayan dado de
    alta. Un plano nuevo se cubre añadiendo términos al YAML, no código."""
    raw = yaml.safe_load((path or VOCAB_FILE).read_text(encoding="utf-8"))
    I = re.I
    v = {"version": raw["version"]}
    v["header_roles"] = [(role, re.compile(rf"^(?:{_alt(p)})\.?$", I)) for role, p in raw["header_roles"].items()]
    pre, conn, tl = _alt(raw["elevation_prefixes"]), _alt(raw["to_tangent_line"]), _alt(raw["tangent_line"])
    v["el"] = re.compile(rf"^\s*(?:(?:{pre})\.|(?:{pre})(?=\s*[+\-±]?\s*\d)|(?:{pre})(?=\s*[+\-±]))\s*([+\-±])?\s*(\d[\d.,]*)?", I)
    v["to_tl"] = re.compile(rf"^\s*([+\-])\s*(\d[\d.,]*)\s*(?:{conn})\s*(?:B\.?)?(?:{tl})", I)
    v["tl"] = re.compile(rf"\b(?:{tl})(?:\b|$)", I)
    v["tltl"] = re.compile(rf"(?:{tl})\s*[-/–]\s*(?:{tl})\s*[:=]?\s*(\d[\d.,]*)", I)
    v["hold"] = re.compile(_alt(raw["hold"]), I)
    v["head_types"] = [(re.compile(_alt(p), I), k) for k, p in raw["head_types"].items()]
    v["supports"] = [(re.compile(_alt(p), I), k) for k, p in raw["supports"].items()]
    v["design_labels"] = [(k, re.compile(rf"^(?:{_alt(p)})", I)) for k, p in raw["design_labels"].items()]
    v["weight_exclude"] = re.compile(_alt(raw["weight_label_exclude"]), I) if raw.get("weight_label_exclude") else None
    v["weight_labels"] = [(k, re.compile(rf"^(?:{_alt(p)})", I)) for k, p in raw["weight_labels"].items()]
    v["code"] = re.compile(f"({_alt(raw['design_codes'])})", I)
    v["inner_diameter"] = re.compile(rf"(?:{_alt(raw['inner_diameter'])})\s*(?:/\s*(?:I\.D\.|D\.I\.))?\s*[ØøO⌀]?\s*(\d[\d.,]*)?", I)
    v["inner_diameter_after"] = re.compile(
        rf"[ØøO⌀]\s*(\d[\d.,]*)\s*(?:mm\s*)?(?:{_alt(raw.get('inner_diameter_after', []))})", I) \
        if raw.get("inner_diameter_after") else None
    v["class_keywords"] = [(k, re.compile(_alt(p), I)) for k, p in raw["class_keywords"].items()]
    v["tangent_length_labels"] = re.compile(_alt(raw["tangent_length_labels"]), I)
    v["support_base_labels"] = re.compile(_alt(raw["support_base_labels"]), I)
    secs = raw.get("table_sections") or {}
    v["section_accessories"] = re.compile(_alt(secs["accessories"]), I) if secs.get("accessories") else None
    v["section_nozzles"] = re.compile(_alt(secs["nozzles"]), I) if secs.get("nozzles") else None
    v["deleted"] = re.compile(rf"\b(?:{_alt(raw['deleted_marks'])})\b", I) if raw.get("deleted_marks") else None
    v["not_applicable"] = re.compile(rf"^\s*(?:{_alt(raw['not_applicable'])})\s*$", I) if raw.get("not_applicable") else None
    v["datasheet_rows"] = [(fld, re.compile(rf"^\s*(?:{_alt(p)})[\s*:.]*$", I))
                           for fld, p in (raw.get("datasheet_rows") or {}).items()]
    v["note_call"] = re.compile(raw["note_call"]) if raw.get("note_call") else None
    v["range_sep"] = re.compile(_alt(raw["range_separators"]), I) if raw.get("range_separators") else None
    v["range_takes_max"] = set(raw.get("range_takes_max") or [])
    return v


VOCAB = load_vocab()
RULES_VERSION = "det-rules-v8"
VERSION = f"{RULES_VERSION}+{VOCAB['version']}"     # = extractions.extractor_version (entra en la huella de la orden)
EL_RE = VOCAB["el"]
HOLD_RE = VOCAB["hold"]
HEAD_TYPES = VOCAB["head_types"]
SUPPORTS = VOCAB["supports"]
DESIGN_LABELS = VOCAB["design_labels"]
WEIGHT_LABELS = VOCAB["weight_labels"]
CODE_RE = VOCAB["code"]
ID_RE = VOCAB["inner_diameter"]
TLTL_RE = VOCAB["tltl"]


HEADER_ROLES = VOCAB["header_roles"]      # [(papel, regex de la palabra de cabecera)]

TO_TL_RE = VOCAB["to_tl"]

"""Lectura de textos sueltos: marcas de boquilla, grupos de marcas, números, tamaños, ratings y ángulos.

Parte de ``vellum.fase02_extraccion.determinista`` (viene de ``extract/deterministic.py``)."""
from __future__ import annotations

import re

from vellum.core.contrato import unidades as U


MARK_RE = re.compile(r"^([A-Z]{1,3})\s?0*(\d{1,3})([A-Z]?)$")
RANGE_RE = re.compile(r"^([A-Z]{1,3})0*(\d{1,3})\s*(?:-|÷|TO|A)\s*(?:[A-Z]{1,3})?0*(\d{1,3})$")
NUM_RE = re.compile(r"[-+]?\d[\d.,]*")
UNIT_RE = re.compile(r"\(([^)]*)\)|\[([^\]]*)\]")
FLANGE = [("LWN", r"\bL\.?\s?W\.?\s?N\b"), ("WN", r"\bW\.?\s?N\b"), ("SO", r"\bS\.?O\b"), ("BL", r"\bBLIND\b|\bBL\b"),
          ("LJ", r"\bL\.?J\b"), ("SW", r"\bS\.?W\b"), ("THD", r"\bNPT\b|\bTHD\b"), ("PAD", r"\bPAD\b"), ("PIPE", r"\bPIPE\b")]
FACING = [("RTJ", r"\bR\.?T\.?J\b"), ("RF", r"\bR\.?F\b"), ("FF", r"\bF\.?F\b")]


def norm_mark(text: str) -> str | None:
    t = re.sub(r"[\s.]", "", (text or "").upper())
    m = MARK_RE.match(t)
    return f"{m.group(1)}{int(m.group(2))}{m.group(3)}" if m else None


def expand_marks(text: str) -> list[str]:
    t = re.sub(r"\s+", "", (text or "").upper())
    parts = re.split(r"[/,;]", t) if re.search(r"[/,;]", t) and not RANGE_RE.match(t) else [t]
    out = []
    for p in parts:
        g = re.fullmatch(r"([A-Z]{1,3})0*(\d{1,3})((?:-\d{1,3}){2,})", p)       # L1-3-5 → L1, L3, L5
        if g:
            out += [f"{g.group(1)}{int(n)}" for n in [g.group(2)] + g.group(3).strip("-").split("-")]
            continue
        m = RANGE_RE.match(p)
        if m and 0 < int(m.group(3)) - int(m.group(2)) < 40:
            out += [f"{m.group(1)}{i}" for i in range(int(m.group(2)), int(m.group(3)) + 1)]
        elif norm_mark(p):
            out.append(norm_mark(p))
    return out


def number(text: str, prefer: str = "thousands") -> float | None:
    m = NUM_RE.search(text or "")
    if not m:
        return None
    try:
        return U.parse_number(m.group(0).rstrip(".,"), prefer=prefer)
    except ValueError:
        return None


def parse_size(text: str) -> tuple[float | None, str | None, str | None]:
    """(valor, unidad del plano, texto) · '12" [DN 300]' → (12, in) · '1 1/2"' → (1.5, in) · 'DN 300' → (300, DN)."""
    t = (text or "").replace("”", '"').replace("“", '"').replace("''", '"')
    m = re.search(r"(\d+\s+\d/\d|\d+\.\d/\d|\d/\d|\d+(?:[.,]\d+)?)\s*\"", t)
    if m:
        try:
            return U.parse_number(m.group(1).replace(".", " ", 1) if re.match(r"\d+\.\d/\d", m.group(1)) else m.group(1),
                                  prefer="decimal"), "in", m.group(0)
        except ValueError:
            return None, None, None
    m = re.search(r"DN\s*(\d+)", t, re.I)
    if m:
        return float(m.group(1)), "DN", m.group(0)
    return None, None, None


def parse_rating(text: str) -> float | None:
    m = re.search(r"(?:#|CL(?:ASS)?\s*)?(\d{2,4})\s*(#|LB|lbs?)?", (text or "").replace(" ", ""), re.I)
    if not m:
        return None
    v = float(m.group(1))
    return v if v in (75, 125, 150, 250, 300, 400, 600, 900, 1500, 2500) else None


def angle_of(text: str) -> float | None:
    m = re.fullmatch(r"\s*(\d{1,3}(?:[.,]\d+)?)\s*[°º]\s*", text or "")
    return float(m.group(1).replace(",", ".")) if m else None

"""Reglas sobre texto: legibilidad, tipo de fragmento, números, idiomas y formato decimal."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter

# ---------------------------------------------------------------- legibilidad

# Letras griegas que sí se usan en planos (Δ, μ, φ, Ø no es griega). El resto del bloque griego/copto en un plano
# es la firma de una fuente sin tabla Unicode: los dígitos salen como ϭϮϯ.
_GREEK_OK = set("ΔδμπΣσΦφΩωαβθλρτ")
_WORD = re.compile(r"\S+")


_WEIRD = set("^`{}|~&!$%@<>\\")


def is_garbled_word(w: str) -> bool:
    """Palabra ilegible: caracteres de control o de uso privado, griego/copto fuera de lo habitual en planos,
    `^` pegado a letras, o una proporción alta de símbolos raros. Los separadores (----, ====) no cuentan."""
    if any(unicodedata.category(c) in ("Cc", "Co", "Cn") or c == "�" for c in w):
        return True
    if any(0x0370 <= ord(c) <= 0x03FF and c not in _GREEK_OK for c in w):
        return True
    if re.search(r"[A-Za-z]\^|\^[A-Za-z]", w):
        return True
    if len(w) >= 3 and sum(c in _WEIRD for c in w) / len(w) >= 0.25:
        return True
    return False


def garbled_ratio(texts: list[str]) -> tuple[float, int]:
    """(proporción de palabras ilegibles, nº de palabras). Cuenta palabras, no caracteres."""
    words = [w for t in texts for w in _WORD.findall(t)]
    if not words:
        return 0.0, 0
    bad = sum(is_garbled_word(w) for w in words)
    return bad / len(words), len(words)


# ---------------------------------------------------------------- tipo de fragmento

_PLACEHOLDER = re.compile(r"^\(?(HOLD|TBD|T\.B\.D\.?|TBA|N/?A|S/DWG|SEE DRAW\.?|SEE DWG\.?|TO BE DEFINED.*)\)?\"?$", re.I)
_NPS = re.compile(r"^(\d+(?:[.,]\d+)?(?:[ .-]?\d+/\d+)?|\d+/\d+)\s*(\"|”|''|INCH(ES)?|IN)$", re.I)
_DN = re.compile(r"^DN\s*(\d+)$", re.I)
_RATING = re.compile(r"^(?:(\d{3,4})\s*(?:#|LBS?)|(?:CL(?:ASS)?\.?)\s*(\d{3,4})|PN\s*(\d{1,3})|#\s*(\d{3,4}))$", re.I)
_ANGLE = re.compile(r"^([+-]?\d+(?:[.,]\d+)?)\s*[°º]$")
_ELEV = re.compile(r"^(?:EL\.?|ELEV\.?)\s*([+±-]?\s*\d[\d.,]*)$|^([+±]\s?\d[\d.,]*)$", re.I)
_FTIN = re.compile(r"^(\d+)'\s*-?\s*(\d+)(?:\s+(\d+)/(\d+))?\"?$")
_MARK = re.compile(r"^[A-Z]{1,3}\d{1,3}[A-Z]?(?:[/-][A-Z]{0,3}\d{0,3}[A-Z]?)?$")
_NOT_MARK = re.compile(r"^(A[0-4]|M\d{2}|DN\d+|PN\d+|SCH\d+|CL\d+|[A-Z]\d{1,2}-[A-Z]\d{1,2})$")
_NUM = re.compile(r"^[+-]?\d[\d.,]*(?:\s*MM)?$", re.I)
_UNIT = [(re.compile(r"kg/cm", re.I), "kg/cm²"), (re.compile(r"\bkpa\b", re.I), "kPa"), (re.compile(r"\bbar", re.I), "bar"),
         (re.compile(r"\bmm\b", re.I), "mm"), (re.compile(r"\bkg\b", re.I), "kg")]


def token_kind(text: str) -> str:
    t = text.strip()
    if not t:
        return "TEXT"
    if _PLACEHOLDER.match(t):
        return "PLACEHOLDER"
    if _DN.match(t):
        return "DN"
    if _RATING.match(t):
        return "RATING"
    if _NPS.match(t):
        return "NPS"
    if _ANGLE.match(t):
        return "ANGLE"
    if _ELEV.match(t):
        return "ELEVATION"
    if _FTIN.match(t):
        return "DIMENSION"
    if _MARK.match(t) and not _NOT_MARK.match(t):
        return "NOZZLE_MARK"
    if _NUM.match(t):
        digits = re.sub(r"\D", "", t)
        return "DIMENSION" if len(digits) >= 2 else "TEXT"
    return "TEXT"


def parse_number(s: str, number_format: str | None, kind: str | None = None) -> float | None:
    """Número de un texto según el formato decimal del documento. '1.600' en un plano en mm es 1600."""
    s = s.strip().replace(" ", "").replace("±", "").upper().removesuffix("MM")
    m = re.search(r"[+-]?\d[\d.,]*", s)
    if not m:
        return None
    n = m.group(0).rstrip(".,")
    if not n or n in "+-":
        return None
    has_dot, has_comma = "." in n, "," in n
    if has_dot and has_comma:
        dec = "," if n.rfind(",") > n.rfind(".") else "."
    elif has_comma:
        dec = "," if number_format != "DECIMAL_POINT" or not re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+", n) else None
    elif has_dot:
        thousands_like = re.fullmatch(r"[+-]?\d{1,3}(\.\d{3})+", n) is not None
        if thousands_like and (number_format == "DECIMAL_COMMA" or kind == "DIMENSION"):
            dec = None
        else:
            dec = "."
    else:
        dec = None
    if dec == ",":
        n = n.replace(".", "").replace(",", ".")
    elif dec == ".":
        n = n.replace(",", "")
    else:
        n = n.replace(".", "").replace(",", "")
    try:
        return float(n)
    except ValueError:
        return None


def numeric_and_unit(text: str, kind: str, number_format: str | None) -> tuple[float | None, str | None]:
    t = text.strip()
    if kind == "NPS":
        m = re.match(r"^(\d+)?(?:[.,](\d+))?(?:[ .-]?(\d+)/(\d+))?", t)
        whole = re.match(r"^(\d+)\s*[ .-]\s*(\d+)/(\d+)", t)
        frac = re.match(r"^(\d+)/(\d+)", t)
        if whole and int(whole.group(3)):
            v = int(whole.group(1)) + int(whole.group(2)) / int(whole.group(3))
        elif frac and int(frac.group(2)):
            v = int(frac.group(1)) / int(frac.group(2))
        elif whole or frac:
            v = None                  # «1/0"»: fracción imposible, no es un número
        else:
            v = parse_number(t, number_format) if m else None
        return v, '"'
    if kind == "DN":
        return float(_DN.match(t).group(1)), None
    if kind == "RATING":
        g = [x for x in _RATING.match(t).groups() if x]
        return float(g[0]), ("#" if not t.upper().startswith("PN") else None)
    if kind == "ANGLE":
        return parse_number(_ANGLE.match(t).group(1), number_format), "°"
    if kind == "ELEVATION":
        m = _ELEV.match(t)
        return parse_number(m.group(1) or m.group(2), number_format, kind), None
    if kind == "DIMENSION":
        f = _FTIN.match(t)
        if f:
            if f.group(3) and not int(f.group(4)):
                return None, None     # «5'-6 1/0"»: fracción imposible
            inches = int(f.group(2)) + (int(f.group(3)) / int(f.group(4)) if f.group(3) else 0)
            return int(f.group(1)) * 12 + inches, "ft-in"
        return parse_number(t, number_format, kind), ("mm" if re.search(r"mm", t, re.I) else None)
    unit = next((u for rx, u in _UNIT if rx.search(t)), None)
    return None, unit


# ---------------------------------------------------------------- documento

_LANG_WORDS = {
    "EN": {"THE", "AND", "OF", "FOR", "WITH", "NOZZLE", "NOZZLES", "SHELL", "WEIGHT", "DESIGN", "PRESSURE", "NOTES",
           "VIEW", "SECTION", "DETAIL", "MATERIAL", "TEMPERATURE", "SUPPORT", "SCALE"},
    "ES": {"DEL", "LOS", "LAS", "PARA", "CON", "PESO", "NOTAS", "VISTA", "SECCIÓN", "SECCION", "DETALLE", "DISEÑO",
           "PRESIÓN", "PRESION", "TEMPERATURA", "TUBULADURAS", "BOQUILLAS", "VIROLA", "FONDO", "SOPORTE", "FALDÓN",
           "ESPESOR", "MATERIALES", "CARGAS", "ORIENTACIONES", "SERVICIO", "TAMAÑO"},
    "DE": {"UND", "DER", "DIE", "DAS", "MIT", "FÜR", "NICHT", "HINWEIS", "BEHÄLTER", "ANSICHT", "SCHNITT", "STUTZEN",
           "WERKSTOFF", "GEWICHT", "BODEN", "DACH"},
    "NL": {"VAN", "HET", "VOOR", "MET", "STOMPENLIJST", "TOEBEHOREN", "ZIJAANZICHT", "VOORAANZICHT", "GEWICHT", "LEEG",
           "OMSCHRIJVING", "AANTAL"},
}


def languages_of(texts: list[str]) -> list[str]:
    words = Counter(w.strip(".,:;()[]\"'").upper() for t in texts for w in t.split())
    out = []
    for lang, vocab in _LANG_WORDS.items():
        hits = sum(words[v] for v in vocab)
        if hits >= 3:
            out.append(lang)
    return out


_DEC_COMMA = re.compile(r"(?<![\d.,])\d+,\d{1,2}(?![\d.,])")
_DEC_POINT = re.compile(r"(?<![\d.,])\d+\.\d{1,2}(?![\d.,])")


def number_format_of(texts: list[str]) -> str | None:
    comma = sum(len(_DEC_COMMA.findall(t)) for t in texts)
    point = sum(len(_DEC_POINT.findall(t)) for t in texts)
    if comma + point < 3:
        return None
    if comma and point and min(comma, point) / max(comma, point) >= 0.2:
        return "MIXED"
    return "DECIMAL_COMMA" if comma > point else "DECIMAL_POINT"

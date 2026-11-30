"""Datos de diseño y pesos: etiqueta y valor en la misma fila, su unidad y la norma de diseño.

Parte de ``vellum.fase02_extraccion.determinista`` (viene de ``extract/deterministic.py``)."""
from __future__ import annotations

import re

from vellum.core.contrato import unidades as U
from .vocabulario import CODE_RE, DESIGN_LABELS, VOCAB, WEIGHT_LABELS
from .texto import NUM_RE, number, UNIT_RE
from .pagina import center, px
from .lecturas import Readings


# ------------------------------------------------------------------ etiqueta → valor en la misma fila
def _row_value(label: dict, spans: list[dict], want_number: bool = True) -> dict | None:
    lx1, (_, ly) = label["bbox_pt"]["x1"], center(label["bbox_pt"])
    c = [s for s in spans if s is not label and abs(center(s["bbox_pt"])[1] - ly) < px(5)
         and 0 <= s["bbox_pt"]["x0"] - lx1 < px(400) and (not want_number or NUM_RE.search(s["text"]))
         and not any(p.search(s["text"]) for _, p in DESIGN_LABELS + WEIGHT_LABELS)]
    return min(c, key=lambda s: s["bbox_pt"]["x0"]) if c else None


def _unit_in(*texts: str) -> str | None:
    for txt in texts:
        for m in UNIT_RE.finditer(txt):
            u = (m.group(1) or m.group(2) or "").strip()
            if U.unit_def(u):
                return u
        # la unidad empieza donde empieza una palabra: «T» al final de «MDMT» o de «INT.» no son toneladas, ni
        # «bar» dentro de «mbar» es bar
        for tok in re.findall(r"(?<![A-Za-z])(kg/cm[²2]\s*\(?g?\)?|kgf/cm[²2]|mbar|barg|bar\(g\)|bar|kPa|MPa|psig?|°C|ºC|°F|mm|kg|t)\b",
                              txt, re.I):
            return tok
    return None


# número suelto: no forma parte de un código («B2», «SA-106», «cm2»)
_FREE_NUM = re.compile(r"(?<![A-Za-z²³])(?<![A-Za-z]-)[-+]?\d[\d.,]*")


def design_value(name: str, text: str) -> float | None:
    """Valor de un dato de diseño en el texto que sigue a su etiqueta, o None si ahí no hay un valor:
    * una llamada a nota («(8)», «(6, 10)») no es el valor (vocabulario: note_call);
    * un número que es parte de un código («B2», «SA-106 Gr. B») no es el valor;
    * en un rango («-170 / +60», «-10/100») los campos de range_takes_max se quedan con el máximo."""
    t = VOCAB["note_call"].sub(" ", text) if VOCAB.get("note_call") else text
    first, free = NUM_RE.search(t), _FREE_NUM.search(t)
    if first is None or free is None or free.start() > first.start():
        return None  # sin número, o el primero va pegado a letras: es un código, no un valor
    nums = [m.group(0).rstrip(".,") for m in _FREE_NUM.finditer(t)]
    vals = []
    for n in nums:
        try:
            vals.append(U.parse_number(n, prefer="decimal"))
        except ValueError:
            pass
    if not vals:
        return None
    if name in VOCAB.get("range_takes_max", ()) and len(vals) >= 2 and VOCAB.get("range_sep") \
            and VOCAB["range_sep"].search(t):
        return max(vals)
    return vals[0]


_WEIGHT_VALUE = re.compile(r"^\s*[:=]?\s*[-–]?\s*\d[\d.,\s]*\s*(?:kgs?|t|tons?|lbs?)?\s*\.?\s*$", re.I)
_FORCE_UNIT = re.compile(r"\((?:k?N)\)|\bk?N\b(?!\.)")


def _weight_cell(v: dict, label: dict, spans: list[dict]) -> bool:
    """Si el valor que sigue a un rótulo de peso es de verdad un peso:
    * una cifra con, como mucho, su unidad («10.- OPEN NOZZLES TO BE CLOSED…» es una nota, no 10 kg);
    * positivo, y de una tabla de pesos y no de una de cargas: una fila con varias cifras (Fx, Fy, Fz…) o una columna en newtons
      («(N)» encima) es la tabla de cargas de cimentación (BU-V-110: «EMPTY WEIGHT  - 440321» en N por silleta)."""
    if not _WEIGHT_VALUE.match(v["text"]) or re.match(r"\s*[:=]?\s*[-–]", v["text"]):
        return False                     # una nota, o un valor negativo (un peso no lo es; una carga hacia abajo sí)
    ly = center(label["bbox_pt"])[1]
    nums = [s for s in spans if s is not label and abs(center(s["bbox_pt"])[1] - ly) < px(5)
            and 0 <= s["bbox_pt"]["x0"] - label["bbox_pt"]["x1"] < px(400) and _WEIGHT_VALUE.match(s["text"])]
    if len(nums) >= 2:
        return False
    vx0, vx1 = v["bbox_pt"]["x0"] - px(15), v["bbox_pt"]["x1"] + px(15)
    above = [s for s in spans if 0 < ly - center(s["bbox_pt"])[1] < px(120)
             and s["bbox_pt"]["x1"] > vx0 and s["bbox_pt"]["x0"] < vx1]
    return not any(_FORCE_UNIT.search(s["text"]) for s in above)


def _labels(R: Readings, spans: list[dict]) -> None:
    for s in spans:
        t = s["text"].strip()
        for name, pat in DESIGN_LABELS:
            if pat.search(t):
                v = _row_value(s, spans)
                if v:
                    num = design_value(name, v["text"])
                    if num is not None:
                        R.add("DESIGN_DATA", "DESIGN", name, value=num, unit=_unit_in(v["text"], t), span=v,
                              raw=f"{t}: {v['text']}", conf=0.8)
        for name, pat in WEIGHT_LABELS:
            if pat.search(t):
                if VOCAB.get("weight_exclude") is not None and VOCAB["weight_exclude"].search(t):
                    continue                      # «Operating Weight - Upset Case»: otro caso, no el de operación
                v = _row_value(s, spans)
                if v is None or not _weight_cell(v, s, spans):
                    continue
                num = number(v["text"])
                if num is not None:
                    R.add("WEIGHT", "WEIGHT", name, value=num, unit=_unit_in(v["text"], t) or "kg", span=v,
                          raw=f"{t}: {v['text']}", conf=0.8)
        m = CODE_RE.search(t)
        if m and len(t) < 80:
            R.add("DESIGN_DATA", "DESIGN", "code", text=m.group(1).strip(), span=s, conf=0.8)

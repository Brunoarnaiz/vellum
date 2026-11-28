"""Elevaciones del dibujo: cotas «EL.±», «+NNNN TO T.L.» y ordenadas de los horizontales, con su marca.

Parte de ``vellum.fase02_extraccion.determinista`` (viene de ``extract/deterministic.py``)."""
from __future__ import annotations

import math
import re

from .vocabulario import EL_RE, TO_TL_RE, VOCAB
from .texto import expand_marks, number
from .pagina import center, px, text_frame
from .lecturas import Readings


# ------------------------------------------------------------------ elevaciones del dibujo
SIGNED_RE = re.compile(r"^\s*([+\-])\s*(\d{2,6}(?:[.,]\d+)?)\s*$")     # «+265», «+8340»: cota con signo y nada más


def is_elevation(text: str) -> bool:
    return bool(EL_RE.match(text) or TO_TL_RE.match(text) or SIGNED_RE.match(text))


def _el_value(sp: dict, spans: list[dict]) -> tuple[float | None, str, dict]:
    t = TO_TL_RE.match(sp["text"]) or SIGNED_RE.match(sp["text"])   # «+30700 TO T.L.», «+265» (BF-C-0001)
    if t:
        v = number(t.group(2))
        return ((-1.0 if t.group(1) == "-" else 1.0) * v if v is not None else None), sp["text"], sp
    m = EL_RE.match(sp["text"])
    if not m:
        return None, sp["text"], sp
    sign = -1.0 if m.group(1) == "-" else 1.0
    if m.group(2):
        v = number(m.group(2))
        return (sign * v if v is not None else None), sp["text"], sp
    if "±" in sp["text"] and re.search(r"0[.,]?0*", sp["text"]):
        return 0.0, sp["text"], sp
    loc = text_frame(sp)
    cx, cy = loc(sp)
    half = (max(sp["bbox_pt"]["x1"] - sp["bbox_pt"]["x0"], sp["bbox_pt"]["y1"] - sp["bbox_pt"]["y0"])) / 2
    right = [s for s in spans if s is not sp and -px(6) <= loc(s)[0] - (cx + half) < px(55)
             and abs(loc(s)[1] - cy) < px(4) and re.fullmatch(r"\s*\d[\d.,]*\s*", s["text"])]
    if right:
        r = min(right, key=lambda s: loc(s)[0])
        v = number(r["text"])
        return (sign * v if v is not None else None), f"{sp['text']}{r['text']}", r
    return None, sp["text"], sp


def _marks_in(sp: dict, known: set[str]) -> list[str]:
    return [m for tok in re.split(r"[\s,]+", sp["text"].upper()) for m in expand_marks(tok) if m in known]


def _elevations(R: Readings, spans: list[dict], known: set[str], horizontal: bool) -> str | None:
    els = [s for s in spans if is_elevation(s["text"]) and abs((s.get("angle_deg") or 0) / 90 - round((s.get("angle_deg") or 0) / 90)) < 0.06]
    tl = [s for s in spans if VOCAB["tl"].search(s["text"]) and len(s["text"]) < 20]
    datum = None
    page_btl = any(TO_TL_RE.match(s["text"]) for s in spans)   # la hoja acota «+NNNN TO T.L.»: las «+NNNN» sueltas también
    best: dict[str, tuple[float, float, str, dict]] = {}
    for el in els:
        v, raw, src = _el_value(el, spans)
        if v is None:
            continue
        loc = text_frame(el)
        cx, cy = loc(el)
        if v == 0 and any(abs(loc(t)[0] - cx) < px(150) and abs(loc(t)[1] - cy) < px(22) for t in tl):
            datum = "BTL"
        marks_here = [s for s in spans if s is not el and _marks_in(s, known)]
        rel = [(loc(s)[0] - cx, loc(s)[1] - cy, s) for s in marks_here]
        same_row = [(math.hypot(dx, dy * 3), m) for dx, dy, s in rel if abs(dy) < px(9) and abs(dx) < px(75)
                    for m in _marks_in(s, known)]
        # marcas apiladas encima de la cota (BF-V-0016: «L3 L7 L5» sobre «EL.+ 1100»): todas comparten la cota
        above = [(-dy, s) for dx, dy, s in rel if px(3) < -dy < px(24) and -px(30) < dx < px(60)]
        if same_row:
            # regla 1 · cota compartida: «A2 M1 +34000 TO T.L.» → todas las marcas seguidas del mismo lado
            d0, m0 = min(same_row)
            row = sorted(((dx, s) for dx, dy, s in rel if abs(dy) < px(4) and abs(dx) < px(140)), key=lambda r: abs(r[0]))
            first = next(((dx, s) for dx, s in row if m0 in _marks_in(s, known)), None)
            group = [(d0, m0)]
            if first:
                last = first[0]
                for dx, s in row:
                    if s is first[1] or math.copysign(1, dx) != math.copysign(1, first[0]):
                        continue
                    if abs(dx - last) > px(45):       # hueco: ya no es la misma cadena de marcas
                        break
                    group += [(d0 + 1, m) for m in _marks_in(s, known)]
                    last = dx
        elif above:
            dy0 = min(a[0] for a in above)
            group = [(dy0 * 2, m) for dy, s in above if dy - dy0 < 3 for m in _marks_in(s, known)]
        else:
            # marcas apiladas DEBAJO de la cota («+8340» y debajo «A6», «A4»), en columna y sin huecos
            below = sorted([(dy, s) for dx, dy, s in rel if px(6) < dy < px(100) and abs(dx) < px(30)], key=lambda r: r[0])
            group, last = [], 0.0
            for dy, s in below:
                if dy - last > px(32):
                    break
                group += [(dy * 2, m) for m in _marks_in(s, known)]
                last = dy
        if SIGNED_RE.match(el["text"]) and not group:
            continue
        for d, mark in group:
            if mark not in best or d < best[mark][0]:
                best[mark] = (d, v, raw, src, "BTL" if TO_TL_RE.match(el["text"])
                              or (SIGNED_RE.match(el["text"]) and page_btl) else None)
    if horizontal:
        _ordinates(spans, known, best)
    for mark, (d, v, raw, src, own) in sorted(best.items()):
        dat = own or datum
        R.add("NOZZLE", mark, "elevation", value=v, unit="mm", datum=dat, raw=raw, span=src,
              conf=0.85 if d < 45 else 0.65,
              note=None if dat else "datum no identificado en el plano (sin T.L. en EL ±0.00)")
    if best:
        R.trace.append(f"{len(best)} elevaciones de boquilla (datum {datum or '¿?'})")
    return datum


def _ordinates(spans: list[dict], known: set[str], best: dict) -> None:
    """Regla 2 · horizontales (80V01, 81V01): cotas de ordenada a lo largo del eje, números girados 90° justo encima
    o debajo de cada marca, en la misma x («N5» y debajo «250»)."""
    rot = [s for s in spans if abs(((s.get("angle_deg") or 0) % 180) - 90) < 5 and re.fullmatch(r"\s*\d{2,6}\s*", s["text"])]
    for s in spans:
        for m in _marks_in(s, known):
            mx, my = center(s["bbox_pt"])
            cands = [(abs(center(r["bbox_pt"])[1] - my), r) for r in rot
                     if abs(center(r["bbox_pt"])[0] - mx) < px(10) and px(8) < abs(center(r["bbox_pt"])[1] - my) < px(50)]
            if cands and m not in best:
                dy, r = min(cands, key=lambda c: c[0])
                best[m] = (60 + dy, number(r["text"]), f"{s['text']} · cota de ordenada {r['text']}", r, None)

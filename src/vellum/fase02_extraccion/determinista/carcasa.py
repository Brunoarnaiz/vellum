"""Carcasa, fondos y soporte: diámetro interior por tramo, TL-TL, cotas con rótulo, tipos de fondo, soporte y la clase vista en el plano.

Parte de ``vellum.fase02_extraccion.determinista`` (viene de ``extract/deterministic.py``)."""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import field

from vellum.fase02_extraccion.evidencia import Evidence
from .vocabulario import DESIGN_LABELS, HEAD_TYPES, ID_RE, SUPPORTS, TLTL_RE, TO_TL_RE, VOCAB, WEIGHT_LABELS
from .texto import NUM_RE, number
from .pagina import _along, center, px, _quarter, _square, text_frame
from .lecturas import Readings
from .etiquetas import _row_value


# ------------------------------------------------------------------ carcasa y fondos
def _labelled_dimension(R: Readings, spans: list[dict], label_re, entity: str, key: str, fld: str,
                        datum: str | None, signed: bool = False) -> None:
    """Cota con rótulo: un número junto a un rótulo del vocabulario («34600» sobre «T.T.L TO B.T.L.»,
    «EL. -2500» junto a «B.O.B.R.»). El número está pegado al rótulo en el sistema del texto del rótulo
    (encima, debajo o a un lado), y es el más cercano."""
    for lab in spans:
        # un rótulo es corto; uno largo solo si no lleva cifras («DISTANCE FROM T.T.L. TO B.T.L. / DISTANCIA DE T.T.L.
        # A B.T.L.»): una nota con números no es un rótulo de cota
        if not label_re.search(lab["text"]) or len(lab["text"]) > 90 or (len(lab["text"]) > 40 and NUM_RE.search(lab["text"])):
            continue
        inline = re.search(r"([+\-]?\s*\d[\d.,]{2,})", lab["text"])
        if inline and not re.search(r"\d", label_re.sub("", lab["text"]).replace(inline.group(1), "")):
            cands = [(0.0, lab, inline.group(1))]
        else:
            loc = text_frame(lab)
            lx, ly = loc(lab)
            cands = [(math.hypot(loc(s)[0] - lx, (loc(s)[1] - ly) * 1.5), s, s["text"]) for s in spans if s is not lab
                     and re.fullmatch(r"\s*(?:EL\.?\s*)?[+\-±]?\s*\d[\d.,]{2,}\s*(?:TO\s.*)?", s["text"], re.I)
                     and math.hypot(loc(s)[0] - lx, loc(s)[1] - ly) < px(45)]
        if not cands:
            continue
        d, src, txt = min(cands, key=lambda c: c[0])
        sign = -1.0 if re.search(r"-\s*\d", txt) else 1.0
        v = number(re.sub(r"^\s*EL\.?\s*", "", txt, flags=re.I).lstrip("+-± "))
        v = abs(v) if v is not None else None
        if v is None or v < 50:
            continue
        R.add(entity, key, fld, value=(sign * v if signed else v), unit="mm", datum=datum, span=src,
              raw=f"{txt} · {lab['text']}", conf=0.8 if d < px(25) else 0.65,
              note=f"cota con rótulo «{lab['text']}»")


def _next_value(label: dict, spans: list[dict]) -> dict | None:
    """El número que sigue al rótulo en su misma línea, en el sentido de lectura del rótulo (también si el texto va
    girado, como las cotas «I.D. Ø 2600» de una columna dibujada tumbada), a menos de 80 pt de referencia."""
    loc = text_frame(label)
    lx, ly = loc(label)
    cands = []
    for s in spans:
        if s is label or _quarter(s) != _quarter(label) or not NUM_RE.search(s["text"]):
            continue
        if any(p.search(s["text"]) for _, p in DESIGN_LABELS + WEIGHT_LABELS):
            continue
        x, y = loc(s)
        gap = (x - lx) - (_along(s) + _along(label)) / 2
        if abs(y - ly) < px(5) and -px(2) <= gap < px(80):
            cands.append((gap, s))
    return min(cands, key=lambda c: c[0])[1] if cands else None


def _inside_tangent_lines(s: dict, spans: list[dict]) -> bool:
    """Si la cota cae entre las líneas de tangencia, a lo largo del eje del equipo. El eje es la dirección de la página
    (x o y) en la que los rótulos T.L. están más separados; el giro del rótulo no sirve, porque unos planos lo escriben
    perpendicular al eje y otros a lo largo. Una cota de diámetro fuera de las T.L. es de otra pieza (faldón, anillo
    base, cuna). Sin dos rótulos T.L. no se puede decir nada y la cota vale."""
    tls = [center(t["bbox_pt"]) for t in spans if _square(t) and len(t["text"].strip()) <= 6
           and VOCAB["tl"].search(t["text"])]
    if len(tls) < 2:
        return True
    xs, ys = [p[0] for p in tls], [p[1] for p in tls]
    axis = 0 if max(xs) - min(xs) >= max(ys) - min(ys) else 1
    lo, hi = (min(xs), max(xs)) if axis == 0 else (min(ys), max(ys))
    if hi - lo < px(50):
        return True
    return lo - px(5) <= center(s["bbox_pt"])[axis] <= hi + px(5)


_SIGNED_TO_TL = re.compile(r"^\s*(?:EL\.?\s*)?([+\-])?\s*(\d[\d.,]*)")


def _axis_and_up(spans: list[dict], marks: list[dict], horizontal: bool) -> tuple[int, int, str]:
    """Eje del equipo en la página (0 = x, 1 = y) y sentido hacia arriba (+1 / −1), para ordenar tramos de abajo arriba.

    Eje: la dirección en la que más se separan los rótulos T.L. o, sin ellos, las cotas de diámetro. Sentido: las cotas
    «±NNNN TO T.L.» crecen desde la TL inferior, así que el signo de su correlación con la posición dice dónde está
    arriba (vale también en una columna dibujada tumbada). Sin esas cotas: en la página arriba es y menor, y en un
    equipo horizontal se va de izquierda a derecha."""
    tls = [center(t["bbox_pt"]) for t in spans if _square(t) and len(t["text"].strip()) <= 6 and VOCAB["tl"].search(t["text"])]
    pts = tls if len(tls) >= 2 else [center(s["bbox_pt"]) for s in marks]
    if len(pts) >= 2:
        axis = 0 if max(p[0] for p in pts) - min(p[0] for p in pts) >= max(p[1] for p in pts) - min(p[1] for p in pts) else 1
    else:
        axis = 0 if horizontal else 1
    pairs = []
    for s in spans:
        if not TO_TL_RE.match(s["text"]):
            continue
        m = _SIGNED_TO_TL.match(s["text"])
        v = number(m.group(2)) if m else None
        if v is not None:
            pairs.append((center(s["bbox_pt"])[axis], -v if m.group(1) == "-" else v))
    if len(pairs) >= 3 and len({v for _, v in pairs}) >= 2:
        mp, mv = sum(p for p, _ in pairs) / len(pairs), sum(v for _, v in pairs) / len(pairs)
        cov = sum((p - mp) * (v - mv) for p, v in pairs)
        if cov:
            return axis, (1 if cov > 0 else -1), "TO_TL"
    return axis, (1 if axis == 0 else -1), "PAGINA"


def _shell_heads(R: Readings, spans: list[dict], horizontal: bool, tank: bool, datum: str | None) -> None:
    ids = []
    for s in spans:
        m = ID_RE.search(s["text"])
        if not m and VOCAB["inner_diameter_after"] is not None:
            m = VOCAB["inner_diameter_after"].search(s["text"])      # «Ø20000 inside tank»
        if not m or not _square(s) or not _inside_tangent_lines(s, spans):
            continue
        v, src = (number(m.group(1)), s) if m.group(1) else (None, s)
        if v is None:
            nxt = _next_value(s, spans)
            if nxt:
                v, src = number(nxt["text"]), nxt
        if v and 300 <= v <= 40000:
            ids.append((v, src, s["text"]))
    for s in spans:
        # «ID» suelto, sin puntos: solo es el diámetro interior si la cifra que lo sigue lleva Ø («ID Ø2950 x 13mm») o
        # si es una cota girada a lo largo de su línea («ID 2950» en vertical). Un «ID» horizontal seguido de un número
        # suele ser una cabecera de tabla; las filas «Shell ID» de una hoja de datos van por _datasheet_rows.
        if not re.fullmatch(r"\s*ID\s*", s["text"]) or not _square(s) or not _inside_tangent_lines(s, spans):
            continue
        nxt = _next_value(s, spans)
        if nxt and (re.match(r"\s*[ØøO⌀]", nxt["text"]) or abs(float(s.get("angle_deg") or 0)) % 180 > 45):
            v = number(nxt["text"])
            if v and 300 <= v <= 40000:
                ids.append((v, nxt, f"{s['text']} {nxt['text']}"))
    if ids:
        # diámetro por tramo: cada valor distinto, en la posición de su cota en el dibujo (no la de una nota de fondo
        # «HEAD 2:1 INS.ø 1600», que puede estar en cualquier sitio de la hoja)
        firsts: dict[float, tuple] = {}
        for x in sorted(ids, key=lambda x: any(p.search(x[2]) for p, _ in VOCAB["head_types"])):
            firsts.setdefault(x[0], x)
        axis, up, how = _axis_and_up(spans, [x[1] for x in firsts.values()], horizontal)
        order = sorted(firsts.values(), key=lambda x: up * center(x[1]["bbox_pt"])[axis])
        if len(firsts) > 1 and how == "TO_TL":
            # Varios tramos y las cotas «TO T.L.» dicen dónde está abajo: el diámetro del equipo es el de la primera
            # virola desde la TL inferior (como core/contrato/capas/compat.py: shells[0]).
            v, src, t = order[0]
            R.add("SHELL", "SHELL", "inner_diameter", value=v, unit="mm", span=src, raw=f"{t} {src['text']}".strip(),
                  conf=0.8, note=f"primera virola desde la TL inferior ({len(order)} diámetros; abajo por las cotas TO T.L.)")
        else:
            # Un solo diámetro, o sin forma segura de saber dónde está abajo: el más repetido.
            val, n = Counter(v for v, _, _ in ids).most_common(1)[0]
            v, src, t = next(x for x in ids if x[0] == val)
            R.add("SHELL", "SHELL", "inner_diameter", value=v, unit="mm", span=src, raw=f"{t} {src['text']}".strip(),
                  conf=min(0.95, 0.6 + 0.1 * n))
        if len(firsts) > 1:
            for k, (v2, src2, t2) in enumerate(order, 1):
                R.add("SHELL", str(k), "inner_diameter", value=v2, unit="mm", span=src2,
                      raw=f"{t2} {src2['text']}".strip(), conf=0.7,
                      note="tramo numerado por su posición en el dibujo; la inferencia lo asigna a su tramo")
    for s in spans:
        m = TLTL_RE.search(s["text"])
        if m:
            R.add("SHELL", "SHELL", "height" if tank else "tangent_length", value=number(m.group(1)), unit="mm",
                  span=s, conf=0.85)
    _labelled_dimension(R, spans, VOCAB["tangent_length_labels"], "SHELL", "SHELL",
                        "height" if tank else "tangent_length", datum=None)
    _labelled_dimension(R, spans, VOCAB["support_base_labels"], "SUPPORT", "SKIRT", "elevation_base",
                        datum=None, signed=True)
    heads = []
    for s in spans:
        txt = s["text"]
        if re.search(r"TYPE OF HEADS|TIPO DE FONDOS", txt, re.I):
            v = _row_value(s, spans, want_number=False)
            if v:
                heads.append((v, v["text"], True))
        elif re.search(r"HEAD|FONDO|CABEZAL|ROOF|TECHO", txt, re.I):
            heads.append((s, txt, False))
    found = []
    for s, txt, generic in heads:
        kind = next((k for p, k in HEAD_TYPES if p.search(txt)), None)
        if kind:
            thk = re.search(r"(?:THK|ESP)\.?\s*(?:MIN\.?)?\s*(\d[\d.,]*)", txt, re.I)
            found.append((s, kind, thk, generic))
    if not found:
        return
    keys = ("START", "END") if horizontal else (("ROOF",) if tank else ("BOTTOM", "TOP"))
    specific = [f for f in found if not f[3]]
    if len(specific) >= 2 and not tank:
        # dos textos de fondo: el de arriba (o el de la izquierda en horizontales) es TOP / START
        order = sorted(specific, key=lambda f: f[0]["bbox_pt"]["x0"] if horizontal else f[0]["bbox_pt"]["y0"])
        pairs = [(("START" if horizontal else "TOP"), order[0]), (("END" if horizontal else "BOTTOM"), order[-1])]
    else:
        pairs = [(k, (specific or found)[0]) for k in keys]
    for key, (s, kind, thk, generic) in pairs:
        R.add("HEAD", key, "type", text=kind, span=s, raw=s["text"], conf=0.85 if not generic else 0.75,
              note=None if len(specific) >= 2 or tank else "un solo texto de tipo de fondo: se aplica a los dos")
        if thk:
            R.add("HEAD", key, "thickness", value=number(thk.group(1), prefer="decimal"), unit="mm", span=s,
                  raw=thk.group(0), conf=0.75)


_NOTE_ONLY = re.compile(r"^\s*(?:\(?\s*(?:note\s*)?\d{1,2}\s*\)|\*+)\s*$", re.I)
_INNER = re.compile(r"\bI\.?\s?D\b|INSIDE|INTERN|INTERIOR", re.I)
_LEN_UNIT = re.compile(r"(?<![A-Za-z])(mm|m)(?![A-Za-z])", re.I)


def _datasheet_rows(R: Readings, spans: list[dict], tank: bool) -> None:
    """Filas de una hoja de datos con medidas de la envolvente: «Shell ID   2)   1250 mm», «Length between tangents
    2100 mm», «Tank Diameter *  ID: 20.27 m», «Shell Height* 22 m» (vocabulario: datasheet_rows).

    El rótulo son palabras seguidas en la misma línea, sin cifras; el valor, la primera cifra a su derecha que no sea
    una llamada a nota («2)», «(note 3)»), y tiene que traer unidad de longitud (en el valor o en la palabra que lo
    sigue): sin unidad no se sabe si son mm o m. La conversión a mm es de la fase 03."""
    rows = VOCAB.get("datasheet_rows") or []
    if not rows:
        return
    flat = [s for s in spans if _square(s) and abs(float(s.get("angle_deg") or 0)) < 1 and (s.get("text") or "").strip()]
    for s in flat:
        if NUM_RE.search(s["text"]):
            continue
        y = center(s["bbox_pt"])[1]
        line = sorted((o for o in flat if o is not s and abs(center(o["bbox_pt"])[1] - y) < px(4)
                       and o["bbox_pt"]["x0"] >= s["bbox_pt"]["x0"]), key=lambda o: o["bbox_pt"]["x0"])
        words, x1 = [s], s["bbox_pt"]["x1"]
        for o in line:
            if o["bbox_pt"]["x0"] - x1 > px(12) or NUM_RE.search(o["text"]):
                break
            words.append(o)
            x1 = o["bbox_pt"]["x1"]
        label = " ".join(w["text"].strip() for w in words)
        fld = next((f for f, pat in rows if pat.match(label)), None)
        if fld is None or (fld == "height" and not tank):
            continue
        vals = [o for o in line if o not in words and o["bbox_pt"]["x0"] >= x1 - 1 and o["bbox_pt"]["x0"] - x1 < px(250)]
        val = next((o for o in vals if NUM_RE.search(o["text"]) and not _NOTE_ONLY.match(o["text"])), None)
        if val is None:
            continue
        if fld == "inner_diameter" and not _INNER.search(f"{label} {val['text']}"):
            continue                     # «Tank Diameter 20.27 m» sin «ID»: podría ser el nominal o el exterior
        num = number(val["text"])
        after = val["text"][NUM_RE.search(val["text"]).end():]
        m = _LEN_UNIT.search(after)
        if not m:
            nxt = next((o for o in vals if o["bbox_pt"]["x0"] > val["bbox_pt"]["x0"]), None)
            m = _LEN_UNIT.fullmatch(nxt["text"].strip()) if nxt else None
        if num is None or not m:
            continue
        unit = m.group(1).lower()
        mm = num * 1000 if unit == "m" else num
        if not 300 <= mm <= 100000:
            continue
        target = "height" if tank and fld == "tangent_length" else fld
        R.add("SHELL", "SHELL", target, value=num, unit=unit, span=val, raw=f"{label}: {val['text']}", conf=0.8,
              note="fila de la hoja de datos")


def _supports(R: Readings, spans: list[dict]) -> None:
    for pat, kind in SUPPORTS:
        hits = [s for s in spans if pat.search(s["text"])]
        if hits and not any(r["entity"] == "SUPPORT" and r["key"] == kind and r["field"] == "type" for r in R.items):
            key = "SADDLE-1" if kind == "SADDLE" else kind
            R.add("SUPPORT", key, "type", text=kind, span=hits[0], conf=min(0.9, 0.5 + 0.1 * len(hits)),
                  note=f"{len(hits)} menciones en el documento")


def _class_seen(ev: Evidence, R: Readings) -> str | None:
    txt = " ".join(s["text"] for s in ev.spans[:30000] if s.get("text"))
    for cls, pat in VOCAB["class_keywords"]:
        if pat.search(txt):
            return cls
    sup = {r["key"] for r in R.items if r["entity"] == "SUPPORT"}
    if "SADDLE-1" in sup:
        return "HORIZONTAL_VESSEL"
    if sup & {"SKIRT", "LEGS"}:
        return "VERTICAL_VESSEL"
    return None

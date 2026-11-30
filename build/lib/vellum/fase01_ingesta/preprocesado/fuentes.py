"""Ruta B (FONT_MAP_FIX): reparar el texto ilegible de las fuentes sin tabla Unicode.

Las fuentes rotas del dataset escriben un código en vez del carácter: el número de glifo en las Calibri incrustadas
sin ToUnicode (KZZK^/KE en vez de CORROSION, ϯϬϬ en vez de 300) o un código asignado por orden de aparición en las
Type3 de algunas HDM. El dibujo de cada letra sí es correcto, así que la tabla código → carácter se aprende leyendo:

1. Fuentes rotas del documento: las que tienen al menos un 30 % de palabras ilegibles (las de símbolos, como
   Wingdings, no cuentan: sus casillas y flechas no son texto).
2. Cada tramo de texto en una fuente rota se recorta de la página a alta resolución, girado para quedar horizontal,
   y se lee con OCR de una línea.
3. Votación: si la lectura tiene tantos caracteres como códigos el tramo, cada posición vota «este código es esta
   letra». Los tramos que no cuadran se alinean después con la tabla provisional. El voto pesa la confianza del OCR.
4. Gana la letra con al menos la mitad del peso. Un código aparece decenas de veces, así que un error suelto del OCR
   no cambia el resultado. Lo que no se pueda decidir queda como U+FFFD.
5. Se traduce todo el texto de esas fuentes conservando las coordenadas exactas de la capa de texto.

La tabla se aprende por documento: el mismo código puede significar letras distintas en otro PDF.
"""

from __future__ import annotations

import difflib
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace

import numpy as np
import pymupdf

from .. import config
from .ocr import render_gray
from .paginas import RawSpan, even_chars
from .texto import garbled_ratio, is_garbled_word

SYMBOL_FONT = re.compile(r"wingding|webding|symbol|dingbat|marlett|zapf|bookshelf|mt ?extra", re.I)
UNKNOWN = "�"


def is_symbol_font(name: str | None) -> bool:
    return bool(name) and bool(SYMBOL_FONT.search(name))


def quality_text(s: RawSpan) -> str:
    """Texto del fragmento sin las letras de fuentes de símbolos (casillas, flechas): no son texto ilegible."""
    if not s.fonts or not any(is_symbol_font(f) for f in s.fonts):
        return s.text
    return " ".join("".join(c for (c, _), f in zip(s.chars, s.fonts) if not is_symbol_font(f)).split())


def is_symbol_span(s: RawSpan) -> bool:
    return bool(s.fonts) and any(s.fonts) and all(f is None or is_symbol_font(f) for f in s.fonts)


def is_legible(s: RawSpan) -> bool:
    """Un fragmento es legible si menos de la mitad de sus palabras (sin símbolos) son ilegibles."""
    if s.source != "PDF_TEXT":
        return True
    if is_symbol_span(s):
        return True
    ratio, n = garbled_ratio([quality_text(s)])
    return n == 0 or ratio < 0.5


def _is_sep(c: str, f: str | None, broken: set[str]) -> bool:
    """Separador real: espacio añadido al unir fragmentos, o espacio de una fuente que no está rota.
    En una fuente rota hasta el código 0x20 puede ser una letra."""
    return f is None or (f not in broken and c == " ")


def _font_words(s: RawSpan) -> list[tuple[str, str | None]]:
    """(palabra, fuente) del fragmento: corta en espacios y en cambios de fuente."""
    out, cur, cur_f = [], [], None
    for (c, _), f in zip(s.chars or [], s.fonts or [None] * len(s.chars or [])):
        if f is None or c == " ":
            if cur:
                out.append(("".join(cur), cur_f))
            cur, cur_f = [], None
            continue
        if cur and f != cur_f:
            out.append(("".join(cur), cur_f))
            cur = []
        cur.append(c)
        cur_f = f
    if cur:
        out.append(("".join(cur), cur_f))
    return out


def broken_fonts(spans_by_page: list[list[RawSpan]]) -> set[str]:
    n, bad = Counter(), Counter()
    for spans in spans_by_page:
        for s in spans:
            for w, f in _font_words(s):
                if f is None or is_symbol_font(f):
                    continue
                n[f] += 1
                bad[f] += is_garbled_word(w)
    return {f for f in n if bad[f] >= 3 and bad[f] / n[f] >= 0.3}


# ---------------------------------------------------------------- signos de ancho cero

FAKE_GAP_EM = 0.42     # hueco máximo (en tamaños de letra) que es solo el signo: «.» + espacio real ya mide 0,48


def absorb_zero_width(s: RawSpan, broken: set[str]) -> RawSpan:
    """En las Calibri rotas del dataset, «.», «,» y «/» llegan con una caja de ancho cero, y el sitio donde está
    dibujado el signo aparece como un espacio que mete MuPDF (unas veces sin fuente y otras con la fuente rota).
    No es un separador ni un código: es el propio signo. Aquí se quita ese espacio y su caja pasa al signo, así el número no se parte («8. 4»), el
    recorte que se lee incluye el signo (si no, nunca se aprende) y la caja de la palabra es la real.
    Un espacio de verdad tras el signo deja un hueco mayor y se conserva."""
    if not s.fonts or not s.chars or not any(c == " " for c, _ in s.chars):
        return s
    horizontal = round(s.angle / 90.0) % 2 == 0

    def along(b):
        return (b[2] - b[0]) if horizontal else (b[3] - b[1])

    def across(b):
        return (b[3] - b[1]) if horizontal else (b[2] - b[0])

    chars, fonts, changed = [], [], False
    for (c, b), f in zip(s.chars, s.fonts):
        if c == " " and (f is None or f in broken) and chars and fonts[-1] in broken and chars[-1][0] != " ":
            pc, pb = chars[-1]
            em = s.size or across(pb) or 1.0
            if along(pb) < 0.02 * em and 0 < along(b) < FAKE_GAP_EM * em:
                chars[-1] = (pc, (min(pb[0], b[0]), min(pb[1], b[1]), max(pb[2], b[2]), max(pb[3], b[3])))
                changed = True
                continue
        chars.append((c, b))
        fonts.append(f)
    return replace(s, chars=chars, fonts=fonts) if changed else s


# ---------------------------------------------------------------- tramos a leer

@dataclass
class Unit:
    page: int
    font: str
    codes: list[str | None]          # códigos de la fuente; None = separador real
    bbox: tuple[float, float, float, float]
    rotate: int                      # giro (horario) que deja el texto horizontal


def units_of(s: RawSpan, broken: set[str], page: int) -> list[Unit]:
    """Tramos del fragmento escritos en una fuente rota (un fragmento puede mezclar fuentes)."""
    if not s.fonts or s.mode == 3 or s.degenerate:
        return []
    s = absorb_zero_width(s, broken)
    q = round(s.angle / 90.0)
    if abs(s.angle - q * 90) > 3:
        return []
    rotate = int(q % 4) * 90
    out, run, run_font, boxes = [], [], None, []

    def close():
        while run and run[-1] is None:
            run.pop()
        if run and boxes:
            out.append(Unit(page, run_font, list(run), (min(b[0] for b in boxes), min(b[1] for b in boxes),
                                                        max(b[2] for b in boxes), max(b[3] for b in boxes)), rotate))

    for (c, b), f in zip(s.chars, s.fonts):
        if _is_sep(c, f, broken):
            if run:
                run.append(None)
            continue
        if f in broken and (not run or f == run_font):
            run.append(c)
            run_font = f
            boxes.append(b)
            continue
        close()
        run, boxes = ([c], [b]) if f in broken else ([], [])
        run_font = f if f in broken else None
    close()
    return out


def crop_of(dl: pymupdf.DisplayList, u: Unit) -> np.ndarray:
    x0, y0, x1, y1 = u.bbox
    horizontal = u.rotate in (0, 180)
    h = (y1 - y0) if horizontal else (x1 - x0)
    h = max(h, 1.0)
    along, across = 0.2 * h, 0.06 * h
    px, py = (along, across) if horizontal else (across, along)
    zoom = min(12.0, max(2.0, config.CROP_TEXT_PX / h))
    img = render_gray(dl, (x0 - px, y0 - py, x1 + px, y1 + py), zoom, u.rotate)
    return np.pad(img, 10, constant_values=255)


# ---------------------------------------------------------------- aprendizaje

@dataclass
class FontFix:
    broken: set[str]
    maps: dict[str, dict[str, tuple[str, float]]] = field(default_factory=dict)   # fuente → código → (letra, conf)
    stats: dict[str, dict] = field(default_factory=dict)
    span_reads: dict[int, tuple[str, float]] = field(default_factory=dict)       # id(fragmento) → lectura de su recorte
    reader: str | None = None                   # quién leyó los tramos: AZURE_DI · OCR_TESSERACT
    notes: list[str] = field(default_factory=list)

    def apply(self, s: RawSpan) -> RawSpan:
        """Fragmento con el texto traducido. Los que no usan fuentes rotas se devuelven tal cual."""
        if not s.fonts or not any(f in self.broken for f in s.fonts):
            return s
        key = id(s)                       # las lecturas por fragmento se guardan con el fragmento original
        s = absorb_zero_width(s, self.broken)
        chars, confs = [], []
        for (c, b), f in zip(s.chars, s.fonts):
            if f in self.broken:
                ch, cf = self.maps.get(f, {}).get(c, ("" if c == " " else UNKNOWN, 1.0 if c == " " else 0.0))
                if not ch:
                    continue
                chars.append((ch, b))
                if not ch.isspace():
                    confs.append(cf)
            else:
                chars.append((c, b))
        text = " ".join("".join(c for c, _ in chars).split())
        raw = "".join(c for c, _ in s.chars)
        fixed = replace(s, text=text, chars=chars, raw=raw, decode="FONT_MAP_FIX",
                        conf=round(min(confs), 3) if confs else None)
        if UNKNOWN in text:
            # Letras sueltas sin código aprendido: si la lectura del fragmento coincide en todo lo demás, se toman
            # de ella. La posición de cada letra sigue siendo la de la capa de texto.
            patched = patch_unknown(chars, self.span_reads.get(key))
            if patched:
                chars, conf = patched
                fixed = replace(fixed, text=" ".join("".join(c for c, _ in chars).split()), chars=chars,
                                conf=round(min(confs + [conf]), 3))
        if not is_legible(fixed):
            # Códigos que casi no aparecen se quedan sin letra: si el recorte de este fragmento se leyó bien, su
            # texto es la lectura del OCR (la posición sigue siendo la de la capa de texto).
            read = self.span_reads.get(key)
            if read and read[1] >= 0.6:
                return replace(s, text=read[0], chars=even_chars(read[0], s.bbox, s.angle), fonts=None, raw=raw,
                               decode="OCR", conf=round(read[1], 3))
        return fixed

    def summary(self) -> str:
        return f"lectura {self.reader or 'ninguna'} · " + self._summary()

    def _summary(self) -> str:
        parts = [f"{f}: {st['mapped']}/{st['codes']} códigos, {st['coverage']:.0%} de las letras" for f, st in
                 sorted(self.stats.items())]
        return "; ".join(parts)


def patch_unknown(chars: list, read: tuple[str, float] | None, min_conf: float = 0.8):
    """Rellena las letras desconocidas de un fragmento con su lectura, solo si la lectura tiene las mismas letras
    en todas las demás posiciones (sin contar espacios). Devuelve (letras, confianza de la lectura) o None."""
    if not read or read[1] < min_conf:
        return None
    seen = [c for c in read[0] if not c.isspace()]
    idx = [i for i, (c, _) in enumerate(chars) if not c.isspace()]
    if len(seen) != len(idx) or not any(chars[i][0] != UNKNOWN for i in idx):
        return None
    if any(chars[i][0] not in (UNKNOWN, o) for i, o in zip(idx, seen)):
        return None
    out = list(chars)
    for i, o in zip(idx, seen):
        out[i] = (o, chars[i][1])
    return out, read[1]


def _exact(u: Unit, ocr: str) -> bool:
    """La lectura cuadra posición a posición con los códigos (sin el espacio de MuPDF, que no ocupa letra)."""
    return " " not in u.codes and len(ocr) == len(u.codes) and all(c is not None or o == " " for c, o in zip(u.codes, ocr))


def vote(units: list[Unit], reads: list[tuple[str, float]], rounds: int = 3) -> tuple[dict, dict]:
    """Votos ponderados (fuente, código) → Counter(letra), y número de votos por letra.

    Vuelta 0: solo los tramos cuya lectura tiene exactamente un carácter por código. Cada vuelta siguiente vuelve a
    contar desde cero alineando por contenido la lectura con la tabla provisional, así que la basura de los extremos
    (bordes de celda, texto de la celda vecina) no desplaza los votos. Un tramo cuya lectura casa con menos del 60 %
    de lo que ya se sabe no vota: el recorte no era ese texto."""
    clean = []
    for u, (txt, conf) in zip(units, reads):
        ocr = " ".join(txt.split()).strip("| ")          # los bordes de celda se leen como |
        clean.append((u, ocr, conf * (1.0 if len(u.codes) >= 3 else 0.5)) if ocr and conf >= 0.5 else None)

    def fresh():
        return defaultdict(Counter), defaultdict(Counter)

    weight, count = fresh()
    for item in clean:
        if item and _exact(item[0], item[1]):
            u, ocr, w = item
            for c, o in zip(u.codes, ocr):
                if c is not None:
                    weight[(u.font, c)][o] += w
                    count[(u.font, c)][o] += 1

    for _ in range(rounds):
        prov = {k: cnt.most_common(1)[0][0] for k, cnt in weight.items()}
        weight, count = fresh()
        for item in clean:
            if not item:
                continue
            u, ocr, w = item
            dec = "".join(" " if c is None else prov.get((u.font, c), "\0") for c in u.codes)
            known = sum(ch not in ("\0", " ") for ch in dec)
            if known < 2:
                pairs = list(zip(range(len(u.codes)), ocr)) if _exact(u, ocr) else []
                for i, o in pairs:
                    if u.codes[i] is not None:
                        weight[(u.font, u.codes[i])][o] += w
                        count[(u.font, u.codes[i])][o] += 1
                continue
            sm = difflib.SequenceMatcher(None, dec, ocr, autojunk=False)
            ops = sm.get_opcodes()
            agree = sum(i2 - i1 for op, i1, i2, _, _ in ops if op == "equal" and dec[i1:i2].strip())
            if agree / known < 0.6:
                continue
            for op, i1, i2, j1, j2 in ops:
                if op == "equal" or (op == "replace" and i2 - i1 == j2 - j1):
                    for i, j in zip(range(i1, i2), range(j1, j2)):
                        c = u.codes[i]
                        if c is not None:
                            weight[(u.font, c)][ocr[j]] += w
                            count[(u.font, c)][ocr[j]] += 1
    return weight, count


_STYLE = re.compile(r"([,-]?(Bold|Italic|Oblique|Semibold|SemiBold|Light|Black|MT|PS))+$", re.I)


def family_of(font: str) -> str:
    return _STYLE.sub("", font) or font


def decide(weight: dict, count: dict) -> dict[str, dict[str, tuple[str, float]]]:
    """Tabla por fuente. Las variantes de una familia (Calibri y Calibri,Bold) suman sus votos si sus tablas por
    separado coinciden en al menos un 90 % de los códigos que comparten: así la negrita, con pocas palabras,
    aprovecha lo aprendido en la normal. Si no coinciden, cada una se queda con la suya."""
    alone = _decide(weight, count)
    members: dict[str, list[str]] = defaultdict(list)
    for font in {k[0] for k in weight}:
        members[family_of(font)].append(font)
    alias: dict[str, str] = {}
    for fam, fonts in members.items():
        if len(fonts) < 2:
            continue
        ref = max(fonts, key=lambda f: sum(sum(c.values()) for k, c in weight.items() if k[0] == f))
        for f in fonts:
            if f == ref:
                continue
            a, b = alone.get(f, {}), alone.get(ref, {})
            common = [c for c in a if c in b and a[c][1] >= 0.6 and b[c][1] >= 0.6]
            if len(common) >= 5 and sum(a[c][0] == b[c][0] for c in common) / len(common) >= 0.9:
                alias[f] = alias[ref] = "family:" + fam
    if not alias:
        return alone
    pw: dict[tuple, Counter] = defaultdict(Counter)
    pc: dict[tuple, Counter] = defaultdict(Counter)
    for (font, code), cnt in weight.items():
        pw[(alias.get(font, font), code)].update(cnt)
        pc[(alias.get(font, font), code)].update(count[(font, code)])
    pooled = _decide(pw, pc)
    return {font: pooled.get(alias.get(font, font), {}) for font in {k[0] for k in weight}}


def _decide(weight: dict, count: dict) -> dict[str, dict[str, tuple[str, float]]]:
    maps: dict[str, dict[str, tuple[str, float]]] = defaultdict(dict)
    second: dict[tuple, tuple[str, float]] = {}
    for key, cnt in weight.items():
        total = sum(cnt.values())
        ranked = cnt.most_common()
        ch, wb = ranked[0]
        share = wb / total
        if share < config.FONTFIX_MIN_SHARE:
            continue
        if key[1] == " " and (share < 0.8 or wb < 2):     # el espacio de MuPDF solo es letra con votos claros
            continue
        n = count[key][ch]
        maps[key[0]][key[1]] = (ch, round(share * (1 - 0.5 ** n), 3))
        if len(ranked) > 1:
            second[key] = (ranked[1][0], ranked[1][1] / total)
    # Dos códigos con la misma letra (típico: 0 y O, 1 e I): el más débil pasa a su segunda opción si la tiene.
    for font, m in maps.items():
        by_char: dict[str, list[str]] = defaultdict(list)
        for code, (ch, _) in m.items():
            if not ch.isspace():
                by_char[ch].append(code)
        taken = {ch for ch, _ in m.values()}
        for ch, codes in by_char.items():
            if len(codes) < 2:
                continue
            codes.sort(key=lambda c: -sum(weight[(font, c)].values()))
            for code in codes[1:]:
                alt = second.get((font, code))
                if alt and alt[1] >= 0.25 and alt[0] not in taken:
                    m[code] = (alt[0], round(alt[1], 3))
                    taken.add(alt[0])
    return dict(maps)


def learn(doc: pymupdf.Document, spans_by_page: list[list[RawSpan]], reader) -> FontFix | None:
    """Tabla de reparación del documento, o None si no tiene fuentes rotas.
    `reader` lee los tramos escritos en fuentes rotas. Puede ser:
      · el modelo de maquetación de Azure (ocr.AzureLayout): read_units(doc, tramos), una llamada por página;
      · Tesseract (ocr.Tesseract): read_crops(imágenes), un recorte por tramo.
    Si Azure falla, se lee con Tesseract. Sin lector, la tabla queda vacía y las páginas rotas pasan a la ruta C."""
    broken = broken_fonts(spans_by_page)
    if not broken:
        return None
    fix = FontFix(broken)
    units: list[Unit] = []
    owner: dict[int, int] = {}      # nº de tramo → id del fragmento, si el fragmento es un solo tramo
    for pno, spans in enumerate(spans_by_page):
        for s in spans:
            us = units_of(s, broken, pno)
            for u in us:
                if len(us) == 1:
                    owner[len(units)] = id(s)
                units.append(u)
    reads = None
    if reader is not None and units and hasattr(reader, "read_units"):
        try:
            reads = reader.read_units(doc, units)
            fix.reader = getattr(reader, "source", "AZURE_DI")
        except Exception as e:  # noqa: BLE001
            fix.notes.append(f"ruta B: la lectura con Azure falló ({type(e).__name__}: {e}); se lee con Tesseract"[:300])
            from .ocr import crop_reader
            reader = crop_reader()
    if reads is None and reader is not None and units and hasattr(reader, "read_crops"):
        images: list[np.ndarray] = []
        page_of, dl = None, None
        for u in units:
            if u.page != page_of:
                page_of, dl = u.page, doc[u.page].get_displaylist()
            images.append(crop_of(dl, u))
        del dl
        reads = reader.read_crops(images)
        fix.reader = getattr(reader, "source", "OCR_TESSERACT")
    if reads is not None:
        fix.maps = decide(*vote(units, reads))
        for i, sid in owner.items():
            text = " ".join(reads[i][0].split()).strip("| ")
            if text:
                fix.span_reads[sid] = (text, reads[i][1])
    occ: dict[str, Counter] = defaultdict(Counter)
    for spans in spans_by_page:
        for s in spans:
            for (c, _), f in zip(s.chars or [], s.fonts or []):
                if f in broken:
                    occ[f][c] += 1
    for f in broken:
        m = fix.maps.get(f, {})
        total = sum(occ[f].values())
        fix.stats[f] = {"codes": len(occ[f]), "mapped": sum(1 for c in occ[f] if c in m),
                        "coverage": sum(n for c, n in occ[f].items() if c in m) / total if total else 0.0,
                        "units": sum(1 for u in units if u.font == f)}
    return fix

"""Paso 1a (medir formato) y recortes: métricas de cada página, calidad del texto, ruta, vista general y teselas.

Todo en el espacio de la página sin rotar: si el PDF declara rotación se anota en `rotation` y se procesa como 0,
así texto, tablas, regiones y recortes comparten coordenadas.
"""

from __future__ import annotations

import math
import re
import statistics
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pymupdf

from .. import config

A4_AREA = 595.0 * 842.0
PAPER = {"A0": (2384, 3370), "A1": (1684, 2384), "A2": (1191, 1684), "A3": (842, 1191), "A4": (595, 842),
         "LETTER": (612, 792)}


@dataclass
class RawSpan:
    text: str
    bbox: tuple[float, float, float, float]
    angle: float          # grados, 0 = horizontal, 90 = de abajo arriba
    size: float
    mode: int             # 0 relleno, 1 trazo, 3 invisible (render mode del PDF)
    degenerate: bool      # caja sin tamaño: texto colapsado en un punto
    chars: list = None    # [(carácter, (x0, y0, x1, y1))], para partir por palabras o por celdas
    fonts: list = None    # fuente de cada letra, paralela a chars (None en los espacios añadidos al unir)
    raw: str | None = None        # texto crudo antes de repararlo (ruta B); None si no se tocó
    source: str = "PDF_TEXT"      # PDF_TEXT · OCR_TESSERACT · AZURE_DI
    decode: str = "NONE"          # NONE · FONT_MAP_FIX · OCR
    conf: float | None = None     # confianza de la reparación o del OCR, de 0 a 1

    def words(self) -> list[tuple[str, tuple[float, float, float, float]]]:
        """Palabras del fragmento con su caja (unión de las cajas de sus letras)."""
        out, cur = [], []
        for c, b in (self.chars or []):
            if c.isspace():
                if cur:
                    out.append(cur)
                cur = []
            else:
                cur.append((c, b))
        if cur:
            out.append(cur)
        return [("".join(c for c, _ in w), (min(b[0] for _, b in w), min(b[1] for _, b in w),
                                           max(b[2] for _, b in w), max(b[3] for _, b in w))) for w in out]


def even_chars(text: str, bbox, angle: float) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Cajas de letra aproximadas para texto sin posición por letra (OCR): reparte la caja a partes iguales en el
    sentido de lectura. Basta para partir el texto por palabras o por celdas."""
    x0, y0, x1, y1 = bbox
    n = max(len(text), 1)
    q = int(round(angle / 90.0)) % 4
    out = []
    for i, c in enumerate(text):
        a, b = i / n, (i + 1) / n
        if q == 0:
            box = (x0 + a * (x1 - x0), y0, x0 + b * (x1 - x0), y1)
        elif q == 1:      # de abajo arriba
            box = (x0, y1 - b * (y1 - y0), x1, y1 - a * (y1 - y0))
        elif q == 3:      # de arriba abajo
            box = (x0, y0 + a * (y1 - y0), x1, y0 + b * (y1 - y0))
        else:
            box = (x1 - b * (x1 - x0), y0, x1 - a * (x1 - x0), y1)
        out.append((c, box))
    return out


# ---------------------------------------------------------------- extracción

def extract_spans(page: pymupdf.Page) -> list[RawSpan]:
    """Fragmentos de texto con su posición, modo de dibujo y las letras sueltas unidas.

    El texto sale de `rawdict`, que conserva los códigos crudos de las fuentes sin tabla Unicode (KZZK^/KE en vez de
    CORROSION): la ruta B los necesitará para repararlos. El modo de dibujo (visible o invisible) sale del rastro de
    texto, emparejando cada letra por su punto de origen.

    Hay PDF que escriben cada letra por separado (30V07, 31V07) y otros que parten cada palabra: se unen los
    fragmentos consecutivos que siguen la misma línea base con poco hueco, con un espacio cuando el hueco lo pide.
    La altura de referencia es la de la caja, porque algunos PDF declaran tamaños de letra diminutos.
    """
    modes: dict[tuple[float, float], int] = {}
    trace_box: dict[tuple[float, float], tuple] = {}
    for t in page.get_texttrace():
        for c in t["chars"]:
            key = (round(c[2][0], 1), round(c[2][1], 1))
            modes[key] = int(t["type"])
            trace_box[key] = tuple(c[3])
    pieces = []
    for b in page.get_text("rawdict")["blocks"]:
        if b.get("type") != 0:
            continue
        for line in b["lines"]:
            dx, dy = line["dir"]
            angle = round(math.degrees(math.atan2(-dy, dx)), 1) % 360
            for s in line["spans"]:
                chars = s["chars"]
                text = "".join(c["c"] for c in chars)
                if not text.strip():
                    continue
                if s["font"].startswith("Type3"):
                    # En las Type3, rawdict pone la caja de cada letra bajo la línea base (el texto queda casi una
                    # línea más abajo de donde se ve). El rastro de texto trae la caja buena.
                    chars = [dict(c, bbox=trace_box.get((round(c["origin"][0], 1), round(c["origin"][1], 1)), c["bbox"]))
                             for c in chars]
                    s = dict(s, bbox=(min(c["bbox"][0] for c in chars), min(c["bbox"][1] for c in chars),
                                      max(c["bbox"][2] for c in chars), max(c["bbox"][3] for c in chars)))
                votes: dict[int, int] = {}
                for c in chars:
                    m = modes.get((round(c["origin"][0], 1), round(c["origin"][1], 1)), 0)
                    votes[m] = votes.get(m, 0) + 1
                x0, y0, x1, y1 = s["bbox"]
                height = abs((y1 - y0) * dx) + abs((x1 - x0) * dy)
                last = chars[-1]["bbox"]
                advance = abs((last[2] - last[0]) * dx) + abs((last[3] - last[1]) * dy)
                end = (chars[-1]["origin"][0] + dx * advance, chars[-1]["origin"][1] + dy * advance)
                pieces.append({"text": text, "bbox": [x0, y0, x1, y1], "angle": angle, "dir": (dx, dy),
                               "h": max(height, 0.01), "size": float(s["size"]), "mode": max(votes, key=votes.get),
                               "start": chars[0]["origin"], "end": end,
                               "chars": [(c["c"], tuple(c["bbox"])) for c in chars], "fonts": [s["font"]] * len(chars)})
    merged: list[dict] = []
    for p in pieces:
        g = merged[-1] if merged else None
        if g and g["mode"] == p["mode"] and abs(g["angle"] - p["angle"]) < 2 and abs(g["h"] - p["h"]) <= 0.2 * g["h"]:
            dx, dy = g["dir"]
            ux, uy = p["start"][0] - g["end"][0], p["start"][1] - g["end"][1]
            along = ux * dx + uy * dy
            across = -ux * dy + uy * dx
            if abs(across) < 0.3 * g["h"] and -0.4 * g["h"] < along < 0.6 * g["h"]:
                sep = " " if along > 0.15 * g["h"] and not g["text"].endswith(" ") and not p["text"].startswith(" ") else ""
                g["text"] += sep + p["text"]
                if sep:
                    g["chars"].append((" ", (g["bbox"][2], g["bbox"][1], p["bbox"][0], g["bbox"][3])))
                    g["fonts"].append(None)
                g["chars"].extend(p["chars"])
                g["fonts"].extend(p["fonts"])
                b = g["bbox"]
                g["bbox"] = [min(b[0], p["bbox"][0]), min(b[1], p["bbox"][1]), max(b[2], p["bbox"][2]), max(b[3], p["bbox"][3])]
                g["end"] = p["end"]
                continue
        merged.append(dict(p, chars=list(p["chars"]), fonts=list(p["fonts"])))
    out = []
    for g in merged:
        x0, y0, x1, y1 = g["bbox"]
        text = " ".join(g["text"].split())
        if not text:
            continue
        degenerate = (x1 - x0) < 0.3 or (y1 - y0) < 0.3
        out.append(RawSpan(text, (x0, y0, x1, y1), g["angle"], round(g["size"], 2), g["mode"], degenerate, g["chars"],
                           g["fonts"]))
    return out


def analysis_image(page: pymupdf.Page) -> tuple[np.ndarray, float]:
    """Render en gris a baja resolución para medir tinta. Devuelve (imagen, píxeles por punto)."""
    pix = page.get_pixmap(dpi=config.ANALYSIS_DPI, colorspace=pymupdf.csGRAY, alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    return img, config.ANALYSIS_DPI / 72.0


def ink_fraction(img: np.ndarray, scale: float, bbox, threshold: int = 200) -> float:
    x0, y0, x1, y1 = bbox
    a, b = max(0, int(x0 * scale)), max(0, int(y0 * scale))
    c, d = min(img.shape[1], int(math.ceil(x1 * scale))), min(img.shape[0], int(math.ceil(y1 * scale)))
    if c <= a or d <= b:
        return 0.0
    return float((img[b:d, a:c] < threshold).mean())


def visibility(spans: list[RawSpan], img: np.ndarray, scale: float, rasters: list[pymupdf.Rect],
               page_rect: pymupdf.Rect) -> list[bool]:
    """Texto que se ve en la página renderizada.

    El modo invisible del PDF por sí solo no basta: hay PDF con las letras dibujadas como trazos y una capa de texto
    invisible encima que sí vale (COMPRESOR-GA1, VESOR_30V07). Se descarta:
      - el texto colapsado en un punto (caja sin tamaño) o fuera de la hoja;
      - el texto sin tinta debajo;
      - en páginas cuyo texto es casi todo visible, el texto invisible que no está sobre una imagen (KU-V-110 rev2).
    """
    total = sum(len(s.text) for s in spans) or 1
    visible_mode = sum(len(s.text) for s in spans if s.mode != 3) / total
    out = []
    for s in spans:
        r = pymupdf.Rect(s.bbox)
        if s.degenerate or not r.intersects(page_rect):
            out.append(False)
        elif ink_fraction(img, scale, s.bbox, 230) <= 0.0:
            out.append(False)
        elif s.mode == 3 and visible_mode >= 0.8 and not any(r.intersects(x) for x in rasters):
            out.append(False)
        else:
            out.append(True)
    return out


def uncovered_glyphs(img: np.ndarray, scale: float, boxes: list[tuple]) -> tuple[int, float]:
    """Manchas de tinta del tamaño de una letra y qué parte no tiene texto extraíble encima.

    Es la huella del texto convertido en trazos (KP-T-710, VESOR_47T05): se ve, pero no hay capa de texto.
    Devuelve (nº de manchas tipo letra, proporción sin texto).
    """
    from scipy import ndimage

    lab, _ = ndimage.label(img < 160)
    cover = np.zeros(img.shape, dtype=bool)
    for x0, y0, x1, y1 in boxes:
        cover[max(0, int(y0 * scale) - 2):int(y1 * scale) + 2, max(0, int(x0 * scale) - 2):int(x1 * scale) + 2] = True
    n = uncovered = 0
    for sl in ndimage.find_objects(lab):
        if sl is None:
            continue
        h, w = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if 5 <= h <= 22 and 2 <= w <= 22:
            n += 1
            if not cover[sl].any():
                uncovered += 1
    return n, (uncovered / n if n else 0.0)


def _overlap(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    area = max(1e-6, (a[2] - a[0]) * (a[3] - a[1]))
    return ix * iy / area


def raster_rects(page: pymupdf.Page) -> list[pymupdf.Rect]:
    page_rect = page.rect
    out = []
    for info in page.get_image_info():
        r = pymupdf.Rect(info["bbox"]) & page_rect
        if r.width > 2 and r.height > 2:
            out.append(r)
    return out


def union_area(rects: list[pymupdf.Rect], page_rect: pymupdf.Rect, step: float = 4.0) -> float:
    """Área cubierta por la unión de rectángulos (rejilla de 4 pt), en fracción de la página."""
    if not rects:
        return 0.0
    w, h = int(page_rect.width / step) + 1, int(page_rect.height / step) + 1
    m = np.zeros((h, w), dtype=bool)
    for r in rects:
        m[int(r.y0 / step):int(math.ceil(r.y1 / step)), int(r.x0 / step):int(math.ceil(r.x1 / step))] = True
    return float(m.mean())


# ---------------------------------------------------------------- clasificación de la página

def paper_size(w: float, h: float) -> str:
    short, long_ = sorted((w, h))
    for name, (s, l) in PAPER.items():
        if abs(short - s) <= 0.03 * s and abs(long_ - l) <= 0.03 * l:
            return name
    return "CUSTOM"


def text_quality(n_chars: int, garbled: float, raster_cov: float, glyph_blobs: int, uncovered: float,
                 text_free_raster: float, ink: float) -> tuple[str, str]:
    """(text_quality, route). Mide legibilidad, no cantidad: el texto roto también tiene muchos caracteres.

    Umbrales calibrados con el inventario de las 112 páginas del dataset.
    """
    if raster_cov >= 0.4 and n_chars < 80:
        return "RASTER_ONLY", "OCR"
    if garbled >= 0.15:
        return "TEXT_GARBLED", "FONT_MAP_FIX"
    if glyph_blobs >= 50 and uncovered >= 0.6:
        return "TEXT_OUTLINED", "OCR"
    if n_chars == 0 and ink >= 0.002 and raster_cov < 0.4:
        return "TEXT_OUTLINED", "OCR"
    if text_free_raster >= 0.03 or (glyph_blobs >= 50 and uncovered >= 0.35):
        return "MIXED", "MIXED"
    return "TEXT_OK", "PDF_TEXT"


def content_rotation(spans: list[RawSpan]) -> int | None:
    weights: dict[int, int] = {}
    for s in spans:
        q = int(round(s.angle / 90.0)) % 4 * 90
        weights[q] = weights.get(q, 0) + len(s.text.strip())
    total = sum(weights.values())
    if total < 20:
        return None
    best = max(weights, key=weights.get)
    return best if weights[best] / total >= 0.6 else 0


_PAGE_LABEL = re.compile(r"\b(?:PAGE|SHEET|HOJA|P[AÁ]G(?:INA)?\.?|BLATT)\s*:?\s*(\d{1,3})\s*(?:OF|DE|/|VON)\s*(\d{1,3})\b", re.I)


def printed_label(texts: list[str]) -> str | None:
    joined = " ".join(texts)
    m = _PAGE_LABEL.search(joined)
    return m.group(0).strip() if m else None


def page_type(doc_type_hint: str, upper_text: str, n_words: int, quality: str, table_area: float,
              ink: float, raster_cov: float, n_pages: int, n_square_boxes: int) -> tuple[str, float]:
    """Tipo de página por reglas. Confianza baja si el texto no es legible: entonces decide sobre todo el tipo de documento."""
    if ink < 0.002 and n_words < 15:
        return "BLANK", 0.9
    legible = quality in ("TEXT_OK", "MIXED")
    has = lambda *ws: any(w in upper_text for w in ws)
    if doc_type_hint == "ORIENTATION":
        return "ORIENTATION_SHEET", 0.8
    if doc_type_hint == "STRUCTURE":
        return "STRUCTURE_SHEET", 0.8
    if doc_type_hint == "DATASHEET":
        if not legible:
            return ("DS_SKETCH", 0.4) if raster_cov > 0.3 else ("DS_PROCESS", 0.3)
        if n_words < 120 and has("ATTACHMENT", "ANEXO"):
            return "DS_ATTACHMENT_SEPARATOR", 0.85
        if has("NOZZLES MECHANICAL", "NOZZLE AND MANHOLE", "NOZZLE SCHEDULE") or (has("NOZZLE") and has("RATING") and has("MARK")):
            return "DS_NOZZLES", 0.75
        if has("SPECIFICATION SHEET", "PROCESS DATA", "TRAY SECTION") or (has("INLET") and has("OUTLET") and not has("RATING")):
            return "DS_PROCESS", 0.6
        if n_square_boxes >= 40:
            return "DS_CHECKBOX_FORM", 0.6
        if has("DESIGN") and has("PRESSURE", "TEMPERATURE"):
            return "DS_DESIGN", 0.7
        if has("FOUNDATION LOAD", "FOUNDATION DATA", "FOUNDATION SKETCH", "CIMENTACI") or (has("FOUNDATION") and n_words < 250):
            return "DS_FOUNDATION", 0.55
        if has("NOTES", "NOTAS"):
            return "DS_NOTES", 0.6
        if n_words < 150:
            return "DS_SKETCH", 0.5
        return "DS_DESIGN", 0.3
    # GA y desconocidos
    if not legible:
        return ("GA_FULL_SHEET", 0.3) if n_pages == 1 else ("GA_VIEWS_SHEET", 0.25)
    if has("ISOMETRIC") and table_area < 0.15:
        return "GA_ISOMETRIC_SHEET", 0.7
    if table_area >= 0.45:
        return "GA_TABLES_SHEET", 0.6
    if has("NOTES", "NOTAS") and n_words > 400 and table_area < 0.1 and ink < 0.04:
        return "GA_NOTES_SHEET", 0.6
    details = len(re.findall(r"\bDETAIL|\bDETALLE", upper_text))
    if details >= 4 and table_area < 0.1:
        return "GA_DETAILS_SHEET", 0.55
    if table_area < 0.03 and n_words < 250:
        return "GA_VIEWS_SHEET", 0.5
    return "GA_FULL_SHEET", 0.55


def square_boxes(drawings: list[dict]) -> int:
    """Casillas de formulario: cuadrados pequeños sin relleno."""
    n = 0
    for d in drawings:
        for it in d["items"]:
            if it[0] == "re":
                r = it[1]
                if 4 <= r.width <= 12 and abs(r.width - r.height) < 1.0:
                    n += 1
    return n


# ---------------------------------------------------------------- imágenes

def render_overview(page: pymupdf.Page, path: Path) -> tuple[int, int, float]:
    """PNG de la página entera con el lado mayor ≤ OVERVIEW_MAX_PX. Devuelve (ancho, alto, píxeles por punto)."""
    zoom = config.OVERVIEW_MAX_PX / max(page.rect.width, page.rect.height)
    zoom = min(zoom, 150 / 72)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    pix.save(path)
    return pix.width, pix.height, zoom


def tile_grid(width_pt: float, height_pt: float) -> list[tuple[int, int, tuple[float, float, float, float]]]:
    """Rejilla de recortes que cubre la página con solape. Cada recorte ≤ TILE_MAX_PX a TILE_DPI."""
    max_pt = config.TILE_MAX_PX * 72.0 / config.TILE_DPI
    ov = config.TILE_OVERLAP_PT

    def axis(total: float) -> list[tuple[float, float]]:
        n = max(1, math.ceil((total - ov) / (max_pt - ov)))
        size = min(max_pt, (total + (n - 1) * ov) / n)
        step = (total - size) / (n - 1) if n > 1 else 0
        return [(i * step, i * step + size) for i in range(n)]

    return [(r, c, (x0, y0, x1, y1)) for r, (y0, y1) in enumerate(axis(height_pt)) for c, (x0, x1) in enumerate(axis(width_pt))]


def render_tile(page: pymupdf.Page, bbox, path: Path) -> tuple[int, int, float]:
    """PNG en gris a TILE_DPI del recorte. Devuelve (ancho, alto, proporción de tinta)."""
    pix = page.get_pixmap(dpi=config.TILE_DPI, clip=pymupdf.Rect(bbox), colorspace=pymupdf.csGRAY, alpha=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    pix.save(path)
    img = np.frombuffer(pix.samples, dtype=np.uint8)
    return pix.width, pix.height, float((img < 200).mean())


def median(values: list[float]) -> float | None:
    return round(statistics.median(values), 2) if values else None

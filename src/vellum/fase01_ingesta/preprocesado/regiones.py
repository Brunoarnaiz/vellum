"""Regiones de una página (versión mínima, por reglas): tablas, imágenes, notas, vistas, blancos anonimizados y norte.

Cada región agrupa un solo tipo de información para que el extractor lea cada cosa en su sitio. Las vistas se
reconocen por su rótulo (ELEVATION, SECTION A-A, DETAIL…) y se les asigna la mancha de dibujo más cercana; lo que
no tiene rótulo queda como OTHER. Confianzas modestas: es la base que luego afinarán visión o LLM.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import numpy as np
import pymupdf

from .paginas import ink_fraction


@dataclass
class Region:
    region_type: str
    bbox: tuple[float, float, float, float]
    confidence: float
    title_text: str | None = None
    is_raster: bool = False
    is_empty_or_hold: bool = False
    table_idx: int | None = None
    rotation: int = 0


def _norm(s: str) -> str:
    return " ".join(unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().upper().split())


_VIEW_RULES = [
    ("VIEW_FOUNDATION", r"FOUNDATION PLAN|FOUNDATION DRAWING|ANCHOR(AGE)? PLAN|PLANO DE (CIMENTACION|FUNDACION)|^CIMENTACION$"),
    ("VIEW_ISOMETRIC", r"ISOMETRIC|ISOMETRICO"),
    ("VIEW_SECTION", r"^SECTION\b|^SECCION\b|\bSECTION [A-Z0-9]+[- ][A-Z0-9]+|\bSECCION [A-Z]-[A-Z]|SCHNITT|DOORSNEDE|SECTION FROM"),
    ("VIEW_DETAIL", r"^DETAIL\b|^DETALLE\b|^DET\. |\bDETAIL [A-Z0-9\"']{1,4}\b|\bDETAILS?$|\bDETALLES?$"),
    ("VIEW_ELEVATION", r"ELEVATION|ALZADO|FRONT VIEW|SIDE VIEW|LATERAL VIEW|GENERAL VIEW|VISTA (FRONTAL|LATERAL|GENERAL)|"
                       r"VOORAANZICHT|ZIJAANZICHT|VIEW FROM [A-Z]\b"),
    ("VIEW_PLAN", r"TOP VIEW|PLAN VIEW|KEY PLAN|^PLAN\b|^PLANTA\b|VISTA (SUPERIOR|EN PLANTA)|ORIENTATION|ORIENTACIONES|"
                  r"BOVENAANZICHT|DRAUFSICHT|ROOF PLAN"),
    ("VIEW_END", r"^VIEW [\"'“”]?[A-Z]{1,2}( ?- ?[A-Z]{1,2})?[\"'“”]?$|^VISTA [\"'“”]?[A-Z]( ?- ?[A-Z])?[\"'“”]?$|END VIEW"),
    ("NORTH_SYMBOL", r"PLANT NORTH|UNIT NORTH|^NORTH$|^NORTE$|TRUE NORTH"),
]
_VIEW_RX = [(t, re.compile(rx)) for t, rx in _VIEW_RULES]
_NOTES_HEAD = re.compile(r"^(GENERAL NOTES|NOTES|NOTE|NOTAS GENERALES|NOTAS|NOTA|HINWEIS(E)?|OPMERKINGEN)\b")
_HOLD = re.compile(r"TO BE DEFINED|\bHOLD\b|\bTBD\b|POR DEFINIR")


def view_type(text: str) -> str | None:
    t = _norm(text)
    if len(t) > 60 or len(t) < 3:
        return None
    for rtype, rx in _VIEW_RX:
        if rx.search(t):
            return rtype
    return None


def _union(boxes):
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _center(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def _inside(pt, b, pad=0.0):
    return b[0] - pad <= pt[0] <= b[2] + pad and b[1] - pad <= pt[1] <= b[3] + pad


def _area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def title_above(bbox, spans: list[dict], max_gap: float = 30.0) -> str | None:
    """Texto justo encima de una caja (rótulo de una tabla)."""
    cands = [s for s in spans if bbox[1] - max_gap <= s["bbox"][3] <= bbox[1] + 2
             and min(s["bbox"][2], bbox[2]) - max(s["bbox"][0], bbox[0]) > 0.5 * (s["bbox"][2] - s["bbox"][0])]
    if not cands:
        return None
    cands.sort(key=lambda s: (round(s["bbox"][1] / 4), s["bbox"][0]))
    return " ".join(s["text"] for s in cands)[:200]


def drawing_blobs(img: np.ndarray, scale: float, masked: list[tuple], page_rect: pymupdf.Rect) -> list[tuple]:
    """Manchas de dibujo: tinta sin texto, tablas ni marco, unida por cercanía. Cajas en puntos."""
    from scipy import ndimage

    mask = img < 200
    for b in masked:
        mask[max(0, int(b[1] * scale) - 1):int(b[3] * scale) + 2, max(0, int(b[0] * scale) - 1):int(b[2] * scale) + 2] = False
    h, w = mask.shape
    m = int(0.03 * min(h, w))
    mask[:m, :] = mask[-m:, :] = False
    mask[:, :m] = mask[:, -m:] = False
    long_h = ndimage.binary_opening(mask, structure=np.ones((1, max(3, int(0.4 * w)))))
    long_v = ndimage.binary_opening(mask, structure=np.ones((max(3, int(0.4 * h)), 1)))
    mask &= ~(long_h | long_v)
    grown = ndimage.binary_dilation(mask, structure=np.ones((13, 13)))
    lab, _ = ndimage.label(grown)
    out = []
    min_area = 0.004 * h * w
    for sl in ndimage.find_objects(lab):
        if sl is None:
            continue
        hh, ww = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if hh * ww >= min_area:
            out.append((sl[1].start / scale, sl[0].start / scale, sl[1].stop / scale, sl[0].stop / scale))
    return out


def blank_boxes(drawings: list[dict], spans: list[dict], img: np.ndarray, scale: float, page_area: float) -> list[tuple]:
    """Rectángulos grandes vacíos (sin texto ni tinta dentro): lo que dejó el borrado del cajetín y similares."""
    out = []
    for d in drawings:
        for it in d["items"]:
            if it[0] != "re":
                continue
            r = it[1]
            b = (r.x0, r.y0, r.x1, r.y1)
            if _area(b) < 0.015 * page_area or _area(b) > 0.5 * page_area:
                continue
            inner = (r.x0 + 4, r.y0 + 4, r.x1 - 4, r.y1 - 4)
            if any(_inside(_center(s["bbox"]), inner) for s in spans):
                continue
            if ink_fraction(img, scale, inner) < 0.002:
                out.append(b)
    return out


def detect_regions(page_rect: pymupdf.Rect, spans: list[dict], tables: list, rasters: list[pymupdf.Rect],
                   drawings: list[dict], img: np.ndarray, scale: float) -> list[Region]:
    """spans: visibles, dicts con 'text', 'bbox', 'angle', 'size'. tables: objetos Table con bbox y title."""
    page_area = page_rect.width * page_rect.height
    regions: list[Region] = []
    for i, t in enumerate(tables):
        hold = sum(1 for row in t.cells for c in row if _HOLD.search(_norm(c)))
        regions.append(Region("TABLE", t.bbox, t.confidence, t.title, table_idx=i, rotation=t.rotation,
                              is_empty_or_hold=hold > 0 and hold >= 0.5 * sum(1 for row in t.cells[t.header_levels:] for c in row if c)))
    table_boxes = [t.bbox for t in tables]
    in_table = lambda b: any(_inside(_center(b), tb, 1) for tb in table_boxes)

    for r in rasters:
        b = (r.x0, r.y0, r.x1, r.y1)
        if _area(b) >= 0.01 * page_area and not in_table(b):
            text_inside = sum(len(s["text"]) for s in spans if _inside(_center(s["bbox"]), b))
            regions.append(Region("OTHER", b, 0.4, None, is_raster=text_inside < 20))

    free = [s for s in spans if not in_table(s["bbox"])]
    # Notas: encabezado + líneas de debajo en la misma columna hasta un hueco grande
    used: set[int] = set()
    by_y = sorted(range(len(free)), key=lambda k: free[k]["bbox"][1])
    for k in by_y:
        s = free[k]
        if k in used or not _NOTES_HEAD.match(_norm(s["text"])) or round(s["angle"]) % 180 != 0:
            continue
        hx0 = s["bbox"][0]
        lh = max(4.0, s["bbox"][3] - s["bbox"][1])
        bottom = s["bbox"][3]
        members = [k]
        width_limit = max(400.0, 0.35 * page_rect.width)
        for j in by_y:
            o = free[j]
            if j in used or j == k or o["bbox"][1] < s["bbox"][1] + 1:
                continue
            if not (hx0 - 20 <= o["bbox"][0] <= hx0 + width_limit):
                continue
            if o["bbox"][1] - bottom > 2.5 * lh:
                if o["bbox"][1] > bottom:
                    break
                continue
            members.append(j)
            bottom = max(bottom, o["bbox"][3])
        if len(members) >= 3:
            used.update(members)
            box = _union([free[j]["bbox"] for j in members])
            text = " ".join(free[j]["text"] for j in members)
            regions.append(Region("NOTES", box, 0.6, s["text"][:120], is_empty_or_hold=bool(_HOLD.search(_norm(text))) and len(text) < 200))

    # Blancos anonimizados
    for b in blank_boxes(drawings, spans, img, scale, page_area):
        if not in_table(b):
            regions.append(Region("ANONYMIZED_BLANK", b, 0.55, None, is_empty_or_hold=True))

    # Vistas y norte por rótulo + mancha de dibujo más cercana
    masked = [s["bbox"] for s in spans] + table_boxes + [r.bbox for r in regions if r.region_type in ("NOTES", "OTHER")]
    blobs = drawing_blobs(img, scale, masked, page_rect)
    taken: set[int] = set()
    for s in free:
        vt = view_type(s["text"])
        if not vt:
            continue
        sb = s["bbox"]
        cx = _center(sb)[0]
        best, best_d = None, None
        for bi, b in enumerate(blobs):
            if bi in taken and vt != "NORTH_SYMBOL":
                continue
            if not (b[0] - 40 <= cx <= b[2] + 40):
                continue
            if _inside(_center(sb), b):
                d = 0.0
            elif b[3] <= sb[1] + 5:
                d = sb[1] - b[3]          # dibujo encima del rótulo (lo habitual)
            elif b[1] >= sb[3] - 5:
                d = (b[1] - sb[3]) * 1.5  # dibujo debajo del rótulo
            else:
                continue
            if d <= 150 and (best_d is None or d < best_d):
                best, best_d = bi, d
        if vt == "NORTH_SYMBOL":
            box = (max(page_rect.x0, sb[0] - 40), max(page_rect.y0, sb[1] - 60),
                   min(page_rect.x1, sb[2] + 40), min(page_rect.y1, sb[3] + 20))
            regions.append(Region(vt, box, 0.5, s["text"][:120]))
            continue
        if best is None:
            regions.append(Region(vt, (sb[0] - 10, sb[1] - 10, sb[2] + 10, sb[3] + 10), 0.3, s["text"][:120]))
            continue
        taken.add(best)
        regions.append(Region(vt, _union([blobs[best], sb]), 0.6 if best_d == 0 or best_d < 60 else 0.45, s["text"][:120]))
    for bi, b in enumerate(blobs):
        if bi not in taken and _area(b) >= 0.02 * page_area:
            regions.append(Region("OTHER", b, 0.3, None))

    # Giro del contenido de cada región
    for r in regions:
        if r.region_type == "TABLE":
            continue
        inside = [s for s in spans if _inside(_center(s["bbox"]), r.bbox)]
        votes: dict[int, int] = {}
        for s in inside:
            q = int(round(s["angle"] / 90.0)) % 4 * 90
            votes[q] = votes.get(q, 0) + len(s["text"])
        if sum(votes.values()) and max(votes.values()) / sum(votes.values()) >= 0.6:   # sin texto legible, sin voto
            r.rotation = max(votes, key=votes.get)
    return regions


PRIORITY = {"TABLE": 0, "NOTES": 1, "ANONYMIZED_BLANK": 2}


def region_of(point, regions: list[Region]) -> int | None:
    """Región a la que pertenece un punto: tabla > notas > blanco > la vista más pequeña > otras."""
    cands = [i for i, r in enumerate(regions) if _inside(point, r.bbox)]
    if not cands:
        return None
    return min(cands, key=lambda i: (PRIORITY.get(regions[i].region_type, 3 if regions[i].region_type != "OTHER" else 4),
                                     _area(regions[i].bbox)))

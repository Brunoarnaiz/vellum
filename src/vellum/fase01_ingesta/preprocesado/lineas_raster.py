"""Líneas de tabla que están dentro de una imagen (hojas escaneadas o montadas con imágenes).

Hay hojas de datos (HDM_30V07 p9-10, HDM_31V07 p8-9) cuya rejilla no tiene ni un trazo vectorial: la página son
bandas de imagen con las líneas y el fondo de color, y encima tiras de texto, también en imagen. Sin líneas el
detector de tablas no ve nada y esas páginas se quedan sin tablas, solo con el OCR suelto.

Aquí se renderiza la página en gris y, solo dentro de las imágenes, se buscan tramos oscuros largos y finos:
horizontales y verticales. Salen como segmentos (`tables.Seg`) y, con `as_drawings`, como trazos con la forma de
`page.get_drawings()`, para que la detección de tablas y la lectura con visión las usen igual que las vectoriales.
Las letras no dan tramos tan largos (entre letra y letra hay hueco), y lo que sale grueso (texto en negrita,
manchas) se descarta por grosor.
"""

from __future__ import annotations

import numpy as np
import pymupdf

from ..tablas import Seg

DPI = 150
DARK = 235            # gris por debajo del cual un píxel es tinta (línea gris fina sobre amarillo ≈ 199)
MIN_LEN_PT = 24.0     # tramo mínimo para ser línea de tabla
MAX_THICK_PT = 2.6    # más grueso que esto no es una línea, es una mancha o texto
GAP_PT = 1.5          # huecos que se cierran dentro de una línea (antialias, juntas entre bandas de imagen)
MIN_IMAGE_PT = 12.0   # imágenes más pequeñas (iconos, tiras de una letra) no se miran
SOLID = 0.93          # fracción del tramo con tinta de verdad (sin los huecos cerrados): las líneas dan 0,97-1;
                      # una palabra en mayúsculas cuyos palos se unen al cerrar huecos, ≤ 0,9
NEAR_INK = 0.3        # tinta máxima justo encima o debajo: las líneas dan ≤ 0,12, el texto ≥ 0,5
GUTTER_PT = 4         # hueco mínimo entre columnas de texto para poner una columna virtual


def _runs(dark: np.ndarray, min_len: int, gap: int) -> list[tuple[int, int, int]]:
    """Tramos horizontales (fila, inicio, fin exclusivo) de al menos min_len píxeles, con huecos ≤ gap cerrados."""
    h, w = dark.shape
    if gap > 0:
        c = np.zeros((h, w + 1), dtype=np.int32)
        np.cumsum(dark, axis=1, out=c[:, 1:])
        idx = np.arange(w)
        lo = np.clip(idx - gap, 0, w)
        hi = np.clip(idx + gap + 1, 0, w)
        left = (c[:, idx] - c[:, lo]) > 0                  # tinta en [x - gap, x)
        right = (c[:, hi] - c[:, idx + 1]) > 0             # tinta en (x, x + gap]
        dark = dark | (left & right)
    pad = np.zeros((h, 1), dtype=bool)
    d = np.diff(np.concatenate([pad, dark, pad], axis=1).astype(np.int8), axis=1)
    sr, sc = np.nonzero(d == 1)
    er, ec = np.nonzero(d == -1)
    keep = (ec - sc) >= min_len
    return list(zip(sr[keep].tolist(), sc[keep].tolist(), ec[keep].tolist()))


def _group(runs: list[tuple[int, int, int]], max_thick: int) -> list[tuple[int, int, int, int]]:
    """Une los tramos de filas de píxeles seguidas que se solapan (una línea de 2-3 px de grueso) en uno solo:
    (fila de arriba, fila de abajo, inicio, fin). Descarta los grupos más gruesos que max_thick."""
    groups: list[list] = []        # [fila_ini, fila_fin, a, b]
    active: list[list] = []
    for r, a, b in sorted(runs):
        active = [g for g in active if g[1] >= r - 1]
        for g in active:
            if min(g[3], b) - max(g[2], a) >= 0.5 * min(g[3] - g[2], b - a):
                g[1], g[2], g[3] = r, min(g[2], a), max(g[3], b)
                break
        else:
            g = [r, r, a, b]
            groups.append(g)
            active.append(g)
    return [tuple(g) for g in groups if g[1] - g[0] + 1 <= max_thick]


def _is_line(dark: np.ndarray, top: int, bot: int, a: int, b: int) -> bool:
    """Una línea es tinta seguida y limpia por los dos lados. El texto que se cuela como tramo largo (el palo de
    las E y las S de una palabra en mayúsculas, unidos al cerrar huecos) tiene huecos y letras justo encima o
    debajo. Se mira saltando una fila a cada lado, que es antialias de la propia línea."""
    solid = dark[top:bot + 1, a:b].any(axis=0).mean()
    above = dark[max(0, top - 3):max(0, top - 1), a:b]
    below = dark[bot + 2:bot + 4, a:b]
    near = max(above.mean() if above.size else 0.0, below.mean() if below.size else 0.0)
    return solid >= SOLID and near <= NEAR_INK


def _lines(dark: np.ndarray, min_len: int, gap: int, thick: int) -> list[tuple[float, int, int]]:
    return [((top + bot + 1) / 2, a, b) for top, bot, a, b in _group(_runs(dark, min_len, gap), thick)
            if _is_line(dark, top, bot, a, b)]


def raster_segments(page: pymupdf.Page, rects: list | None = None, dpi: int = DPI) -> tuple[list[Seg], list[Seg]]:
    """Segmentos horizontales y verticales dibujados dentro de las imágenes de la página (en puntos).
    rects: zonas donde buscar (por defecto, las imágenes de la página que no son diminutas)."""
    if rects is None:
        rects = [pymupdf.Rect(i["bbox"]) & page.rect for i in page.get_image_info()]
    rects = [r for r in rects if r.width >= MIN_IMAGE_PT or r.height >= MIN_IMAGE_PT]
    if not rects:
        return [], []
    zoom = dpi / 72.0
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    inside = np.zeros(img.shape, dtype=bool)
    for r in rects:
        inside[max(0, int(r.y0 * zoom)):int(np.ceil(r.y1 * zoom)), max(0, int(r.x0 * zoom)):int(np.ceil(r.x1 * zoom))] = True
    dark = (img < DARK) & inside
    min_len, gap = int(MIN_LEN_PT * zoom), max(1, int(round(GAP_PT * zoom)))
    thick = max(1, int(round(MAX_THICK_PT * zoom)))
    H = [Seg(y / zoom, a / zoom, b / zoom) for y, a, b in _lines(dark, min_len, gap, thick)]
    V = [Seg(x / zoom, a / zoom, b / zoom) for x, a, b in _lines(dark.T.copy(), min_len, gap, thick)]
    return H, V


def virtual_columns(H: list[Seg], V: list[Seg], words: list[dict], min_rows: int = 3) -> list[Seg]:
    """Columnas de las tablas que solo tienen rayas de fila (hojas de datos de Excel escaneadas: HDM_30V07 p9).

    Una banda es una serie de líneas horizontales con los mismos extremos. Si dentro casi no hay verticales, las
    columnas se ponen donde el texto de casi ninguna fila pasa (hueco de al menos GUTTER_PT, cruzado como mucho
    por el 10 % de las filas con texto). En cada fila la línea solo se pone si ningún texto la cruza: una celda
    que ocupa varias columnas (un valor largo, una nota) queda como una sola. words: dicts con 'bbox'."""
    out: list[Seg] = []
    bands: list[list[Seg]] = []
    for h in sorted((h for h in H if h.length >= 100), key=lambda h: h.pos):
        for band in bands:
            if abs(band[0].a - h.a) <= 6 and abs(band[0].b - h.b) <= 6 and h.pos - band[-1].pos <= 30:
                band.append(h)
                break
        else:
            bands.append([h])
    for band in bands:
        if len(band) < min_rows + 1:
            continue
        a = sorted(h.a for h in band)[len(band) // 2]
        b = sorted(h.b for h in band)[len(band) // 2]
        y0, y1 = band[0].pos, band[-1].pos
        # Verticales de la banda, agrupadas por posición: una columna dibujada a trozos (falta en unas filas)
        # cuenta entera. Las que cubren al menos el 30 % de la banda son columnas reales.
        inside = sorted((v for v in V if a + 3 < v.pos < b - 3 and min(v.b, y1) > max(v.a, y0)), key=lambda v: v.pos)
        cols: list[list[Seg]] = []
        for v in inside:
            if cols and v.pos - cols[-1][0].pos <= 2.0:
                cols[-1].append(v)
            else:
                cols.append([v])
        drawn = [(sum(v.pos for v in c) / len(c), c) for c in cols]
        real = [p for p, c in drawn if sum(min(v.b, y1) - max(v.a, y0) for v in c) >= 0.3 * (y1 - y0)]
        rows = [(p.pos, q.pos) for p, q in zip(band, band[1:]) if q.pos - p.pos >= 4.0]
        row_words: list[list[tuple[float, float]]] = [[] for _ in rows]
        for w in words:
            x0, wy0, x1, wy1 = w["bbox"]
            cx, cy = (x0 + x1) / 2, (wy0 + wy1) / 2
            if a <= cx <= b:
                for i, (ra, rb) in enumerate(rows):
                    if ra <= cy <= rb:
                        row_words[i].append((x0, x1))
                        break
        text_rows = [ws for ws in row_words if ws]
        if len(text_rows) < min_rows:
            continue
        n = int(b - a) + 1
        cover = np.zeros(n, dtype=np.int32)
        for ws in text_rows:
            row = np.zeros(n, dtype=bool)
            for x0, x1 in ws:
                row[max(0, int(x0 - a - 1)):max(0, int(x1 - a + 2))] = True
            cover += row
        limit = max(1, int(0.1 * len(text_rows)))
        free = np.concatenate([[False], cover <= limit, [False]]).astype(np.int8)
        starts, ends = np.nonzero(np.diff(free) == 1)[0], np.nonzero(np.diff(free) == -1)[0]
        for s, e in zip(starts, ends):
            if e - s < GUTTER_PT or s <= 2 or e >= n - 2:      # hueco estrecho o margen de la tabla
                continue
            low = np.nonzero(cover[s:e] == cover[s:e].min())[0]
            x = a + s + (low[0] + low[-1]) / 2
            # Si en el hueco hay una columna dibujada a trozos, la guía va sobre ella y solo completa sus filas.
            near = [(abs(p - x), p, c) for p, c in drawn if a + s - 6 <= p <= a + e + 6]
            column: list[Seg] = []
            if near:
                _, x, column = min(near, key=lambda t: t[0])
            # Tiene que separar texto: filas con palabras a los dos lados, entre las columnas reales que la rodean.
            # Si no, es el blanco a la derecha de una columna ancha (Service) y no se parte.
            lo = max([p for p in real if p < x - 3], default=a)
            hi = min([p for p in real if p > x + 3], default=b)
            both = sum(1 for ws in text_rows if any(lo < (x0 + x1) / 2 < x for x0, x1 in ws)
                       and any(x < (x0 + x1) / 2 < hi for x0, x1 in ws))
            if both < max(2, 0.2 * len(text_rows)):
                continue
            cur = None
            for (ra, rb), ws in zip(rows, row_words):
                drawn_here = any(v.a <= ra + 1.5 and v.b >= rb - 1.5 for v in column)
                crossed = drawn_here or any(x0 - 0.5 <= x <= x1 + 0.5 for x0, x1 in ws)
                if not crossed and cur is not None and abs(cur.b - ra) < 0.5:
                    cur.b = rb
                elif not crossed:
                    cur = Seg(x, ra, rb)
                    out.append(cur)
                else:
                    cur = None
    return out


def draw_guides(png_gray: np.ndarray, guides: list[Seg], clip, zoom: float) -> np.ndarray:
    """Pinta en la imagen (gris, ya recortada) las columnas virtuales: el modelo tiene que ver la misma rejilla
    que se le cuenta en el prompt, si no podría cuadrar el número de celdas con el valor en otra columna."""
    img = png_gray.copy()
    h, w = img.shape
    for g in guides:
        x = int(round((g.pos - clip.x0) * zoom))
        ya, yb = int((g.a - clip.y0) * zoom), int(np.ceil((g.b - clip.y0) * zoom))
        if 0 <= x < w and yb > 0 and ya < h:
            img[max(0, ya):min(h, yb), max(0, x - 1):min(w, x + 1)] = 0
    return img


def as_drawings(H: list[Seg], V: list[Seg]) -> list[dict]:
    """Los segmentos con la forma de `page.get_drawings()` (un trazo por segmento, sin relleno)."""
    out = []
    for s in H:
        p, q = pymupdf.Point(s.a, s.pos), pymupdf.Point(s.b, s.pos)
        out.append({"items": [("l", p, q)], "rect": pymupdf.Rect(s.a, s.pos, s.b, s.pos), "fill": None,
                    "color": (0, 0, 0), "width": 0.5, "type": "s", "raster": True})
    for s in V:
        p, q = pymupdf.Point(s.pos, s.a), pymupdf.Point(s.pos, s.b)
        out.append({"items": [("l", p, q)], "rect": pymupdf.Rect(s.pos, s.a, s.pos, s.b), "fill": None,
                    "color": (0, 0, 0), "width": 0.5, "type": "s", "raster": True})
    return out

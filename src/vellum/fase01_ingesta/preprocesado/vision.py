"""Lectura de tablas con visión (Claude, API de Anthropic) para las rutas C y mixta. Solo si se pide (--vision haiku).

El OCR de página entera deja las tablas medio vacías: palabras cortas pegadas a las líneas (150#, W.N., R.F.) y
cifras que tocan un borde se pierden. Aquí cada tabla con rejilla de líneas se recorta a 300 ppp y un modelo con
visión la transcribe celda a celda. La estructura no se le deja al modelo: las líneas del plano dicen cuántas filas
hay y cuántas celdas tiene cada una, se le dan, y la respuesta solo se acepta si cuadra con ellas.

- Modelo: Haiku (lee igual que Sonnet a 300 ppp y cuesta unas 15 veces menos; ver
  docs/fase01/comparacion_haiku_sonnet_tablas.md). Si su respuesta no cuadra con la rejilla, o la tabla es tan
  ancha que no cabe a buena resolución, se pasa a Sonnet. Si tampoco cuadra, la tabla se queda con el OCR.
- El modelo no da posiciones: cada texto se coloca en la caja de su celda, que sale de las líneas del plano.
- «UNKNOWN» (el modelo no lo lee con seguridad) deja la celda sin valor: nunca se guarda como texto.

Credenciales: las del SDK de Anthropic (ANTHROPIC_API_KEY en el entorno o en el .env, o un perfil de `ant auth
login`). Los modelos se cambian con VELLUM_LLM_HAIKU y VELLUM_LLM_SONNET.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from dataclasses import dataclass, field

import numpy as np
import pymupdf

from .. import config
from ..tablas import MIN_ROW_H, Seg

SOURCE = "CLAUDE_VISION"
DEFAULT_MODEL = "claude-haiku-5-5"
FALLBACK_MODEL = "claude-sonnet-5-5"
UNKNOWN = "UNKNOWN"
INK_DARK = 160        # gris por debajo del cual un píxel es letra (el rojo puro da 76, el azul 29)
INK_MIN_PX = 6        # píxeles de letra mínimos para que una celda no esté vacía
MAX_DROPPED = 0.3     # si hay que descartar más filas de un trozo por texto corrido, se queda entero con el OCR

PROMPT = (
    "Esta imagen es una tabla (o un trozo de tabla) de un plano de ingeniería. Transcríbela celda a celda, sin "
    "interpretar.\n"
    "La tabla tiene {n} filas. Número de celdas de cada fila, de arriba abajo: {counts}.\n"
    "Devuelve solo JSON: {{\"rows\": [[...], ...]}} con exactamente {n} filas y, en cada una, exactamente ese "
    "número de entradas, de izquierda a derecha. Las celdas las marcan las líneas de la tabla: no cuentes como "
    "celda nada que esté fuera de ellas (símbolos de revisión en el margen, cotas).\n"
    "Copia cada celda tal cual, con sus símbolos (\", #, °, ø, ±). Una celda vacía o con solo un punto o un guion "
    "va como \"\". Si una celda ocupa varias filas, escribe su texto en la primera y \"\" en las demás. Si un "
    "texto no se lee con seguridad, pon \"UNKNOWN\": no inventes ni deduzcas valores de otras filas."
)


@dataclass
class Row:
    y0: float
    y1: float
    cells: list[tuple[float, float]]            # (x0, x1) de cada celda, de izquierda a derecha


@dataclass
class TableRead:
    """Resultado de leer una tabla: texto por celda (con su caja) y lo que pasó en cada trozo."""
    cells: list[tuple[tuple[float, float, float, float], str]] = field(default_factory=list)
    areas: list[tuple[float, float, float, float]] = field(default_factory=list)     # trozos leídos con éxito
    models: list[str] = field(default_factory=list)                                  # modelo que leyó cada trozo
    unknown: int = 0
    failed: int = 0                             # trozos que no cuadraron con ningún modelo (se quedan con el OCR)
    misplaced: int = 0                          # filas descartadas por texto corrido (se quedan con el OCR)
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


# ---------------------------------------------------------------- estructura a partir de las líneas

def _cluster(values: list[float], gap: float) -> list[float]:
    out: list[float] = []
    for v in sorted(values):
        if not out or v - out[-1] > gap:
            out.append(v)
    return out


def grid_rows(H: list[Seg], V: list[Seg], bbox, tol: float = 1.5) -> list[Row]:
    """Filas de la tabla y celdas de cada fila, según las líneas que hay dentro de su caja.
    Una fila es la franja entre dos líneas horizontales seguidas; sus celdas, los tramos entre las líneas verticales
    que cruzan esa franja entera. Así una fila de título (sin verticales) es una sola celda y los bloques con
    columnas distintas dentro de la misma rejilla salen cada uno con las suyas.
    Un tramo solo es celda si lo cierra una línea horizontal por arriba o por abajo: la franja de margen entre el
    marco de la hoja y el borde de la tabla (donde van los triángulos de revisión) no lo es.
    Y solo si tiene línea vertical a los dos lados: el hueco en blanco entre dos tablas apiladas (GAD_KP-T-710_rev1,
    entre la de la carcasa y la del techo) no es una fila, y si se cuenta, el modelo, que no la ve, corre todo lo de
    debajo. El borde de la caja vale como lado solo si la tabla no tiene ninguna vertical en ese borde."""
    x0, y0, x1, y1 = bbox
    width = x1 - x0
    # También las líneas parciales: en una cabecera de dos niveles, la raya bajo un grupo (FLANGE sobre RTG, TYPE,
    # FACE, SCH) hace que el modelo vea dos filas; si se cuenta una, junta otras dos más abajo y corre las de en
    # medio (GAD_KP-T-710_rev1). Las celdas que no corta salen en las dos filas: el texto va en la primera.
    hs = [h for h in H if y0 - tol <= h.pos <= y1 + tol
          and min(h.b, x1) - max(h.a, x0) >= max(15.0, 0.08 * width)]
    vs = [v for v in V if x0 - tol <= v.pos <= x1 + tol]
    edges = [e for e in (x0, x1) if not any(abs(v.pos - e) <= 3.0 for v in vs)]
    ys = _cluster([h.pos for h in hs] + [y0, y1], MIN_ROW_H - 0.5)
    # Borde real de la tabla: donde empiezan y acaban la mayoría de sus líneas horizontales largas. La caja puede
    # llegar hasta el marco de la hoja, y un símbolo del margen pegado a una línea la alarga solo en esa fila.
    long_h = sorted(hs, key=lambda h: -h.length)[:max(3, len(hs) // 2)]
    left = sorted(h.a for h in long_h)[len(long_h) // 2] if long_h else x0
    right = sorted(h.b for h in long_h)[len(long_h) // 2] if long_h else x1

    def closed(p: float, q: float, y: float) -> bool:
        covered = sum(max(0.0, min(h.b, q) - max(h.a, p)) for h in hs if abs(h.pos - y) <= MIN_ROW_H - 0.5)
        return covered >= 0.8 * (q - p)

    rows = []
    for a, b in zip(ys, ys[1:]):
        if b - a < MIN_ROW_H:
            continue
        xs = _cluster([v.pos for v in vs if v.a <= a + tol and v.b >= b - tol] + edges, 2.0)
        cells = [(p, q) for p, q in zip(xs, xs[1:]) if q - p >= 2.0 and left - tol <= (p + q) / 2 <= right + tol
                 and (closed(p, q, a) or closed(p, q, b))]
        if cells:
            rows.append(Row(a, b, cells))
    return rows


def chunks(rows: list[Row], max_height: float, max_rows: int) -> list[list[Row]]:
    """Trozos de filas seguidas que caben en una imagen a buena resolución."""
    out: list[list[Row]] = []
    cur: list[Row] = []
    for r in rows:
        if cur and (r.y1 - cur[0].y0 > max_height or len(cur) >= max_rows):
            out.append(cur)
            cur = []
        cur.append(r)
    if cur:
        out.append(cur)
    return out


# ---------------------------------------------------------------- respuesta del modelo

def parse_rows(text: str, counts: list[int]) -> list[list[str]] | None:
    """La respuesta del modelo como filas de celdas, o None si no es JSON o no cuadra con la rejilla."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        rows = json.loads(m.group(0)).get("rows")
    except (ValueError, AttributeError):
        return None
    if not isinstance(rows, list) or len(rows) != len(counts):
        return None
    out = []
    for row, n in zip(rows, counts):
        if not isinstance(row, list) or len(row) != n:
            return None
        out.append([clean_cell(c) for c in row])
    return out


def clean_cell(value) -> str:
    t = " ".join(str(value if value is not None else "").split())
    if t in (".", "-", "–", "—", "·"):
        return ""
    return t.replace("”", '"').replace("“", '"')


def _has_ink(ink: np.ndarray, scale: float, clip, box) -> bool:
    """¿Hay tinta dentro de la caja (sin sus bordes)? ink: imagen en gris del trozo, sin las guías pintadas."""
    x0, y0, x1, y1 = box
    a, b = int((x0 + 1.5 - clip.x0) * scale), int((y0 + 1.2 - clip.y0) * scale)
    c, d = int((x1 - 1.5 - clip.x0) * scale), int((y1 - 1.2 - clip.y0) * scale)
    if c <= a or d <= b:
        return True                                   # celda demasiado pequeña para juzgarla
    return int((ink[max(0, b):d, max(0, a):c] < INK_DARK).sum()) >= INK_MIN_PX


def misplaced(ink: np.ndarray, scale: float, clip, part: list[Row], got: list[list[str]]) -> set[int]:
    """Filas en las que la respuesta, aunque cuadre en número de celdas, pone texto donde la imagen no tiene nada:
    el modelo ha corrido el texto de celda o de fila (HDM_30V07: una nota metida en la celda estrecha de revisión,
    el bloque de cabecera desplazado una celda, una fila bajada a la fila vacía de debajo). Se perdona cuando
    debajo, en la misma columna, hay una celda con tinta que el modelo deja vacía: es una celda que ocupa varias
    filas, con el texto centrado más abajo."""
    bad: set[int] = set()
    for i, (r, texts) in enumerate(zip(part, got)):
        for (cx0, cx1), text in zip(r.cells, texts):
            if len(text.replace(" ", "")) < 2 or text.upper() == UNKNOWN:
                continue
            if _has_ink(ink, scale, clip, (cx0, r.y0, cx1, r.y1)):
                continue
            below = [(q, t) for q, ts in zip(part[i + 1:i + 3], got[i + 1:i + 3])
                     for (qx0, qx1), t in zip(q.cells, ts) if abs(qx0 - cx0) <= 2 and abs(qx1 - cx1) <= 2]
            if not any(t == "" and _has_ink(ink, scale, clip, (cx0, q.y0, cx1, q.y1)) for q, t in below):
                bad.add(i)
    return bad


def _tokens(text: str) -> set[str]:
    return {k for k in (re.sub(r"[^0-9A-Z]", "", t.upper()) for t in (text or "").split()) if len(k) >= 2}


def anchor_conflicts(part: list[Row], got: list[list[str]], anchors) -> set[int]:
    """Filas en las que una palabra que el OCR (o la capa de texto) sitúa en una celda aparece en la respuesta en
    otra celda de esa fila o de una vecina, y no en la suya: el modelo ha corrido el texto. Pasa cuando una fila se
    junta con otra y sobra una vacía más abajo: todas las de en medio caen una fila más allá, sobre texto, y la
    comprobación de tinta no las ve (GAD_KP-T-710_rev1: NAMEPLATE una fila más abajo, ø305x13 en la columna de al
    lado). Una palabra mal leída por el OCR no coincide con nada y no cuenta. Los valores que se repiten (01 en la
    columna de revisión, mm) no marcan una fila solo porque el modelo se salte uno: la otra celda donde el modelo
    pone la palabra tiene que ser una en la que el OCR no la vio. anchors: [(texto, bbox)]."""
    n = len(part)
    seen: dict[str, set[tuple[int, int]]] = {}         # palabra → celdas donde la sitúa el OCR
    for text, (wx0, wy0, wx1, wy1) in anchors or []:
        cx, cy = (wx0 + wx1) / 2, (wy0 + wy1) / 2
        i = next((i for i, r in enumerate(part) if r.y0 <= cy <= r.y1), None)
        if i is None:
            continue
        j = next((j for j, (a, b) in enumerate(part[i].cells) if a <= cx <= b), None)
        if j is not None:
            for k in _tokens(text):
                seen.setdefault(k, set()).add((i, j))
    put: dict[str, set[tuple[int, int]]] = {}          # palabra → celdas donde la pone el modelo
    for i, texts in enumerate(got):
        for j, t in enumerate(texts):
            for k in _tokens(t):
                put.setdefault(k, set()).add((i, j))
    def merged_above(i: int, j: int, q: int, m: int) -> bool:
        """El modelo escribió el texto de una celda que ocupa varias filas en la de arriba y dejó la suya vacía:
        es lo que pide el prompt, no un corrimiento."""
        if not (i - 2 <= q < i) or got[i][j]:
            return False
        (a, b), (c, d) = part[i].cells[j], part[q].cells[m]
        return min(b, d) - max(a, c) >= 0.6 * min(b - a, d - c)

    bad: set[int] = set()
    for k, cells in seen.items():
        missing = cells - put.get(k, set())
        extra = put.get(k, set()) - cells
        for i, j in missing:
            if any(abs(q - i) <= 1 and not merged_above(i, j, q, m) for q, m in extra):
                bad.add(i)
    return {i for i in bad if 0 <= i < n}


def rows_to_drop(bad: set[int], n: int) -> set[int]:
    """Las filas con texto corrido y sus vecinas: un corrimiento rara vez se queda en una sola fila."""
    return {j for i in bad for j in (i - 1, i, i + 1) if 0 <= j < n}


# ---------------------------------------------------------------- lector

class TableVision:
    """Transcribe tablas con Claude. `model` es el modelo principal y `fallback` el de reserva."""
    source = SOURCE

    def __init__(self, model: str | None = None, fallback: str | None = None, client=None):
        self.model = model or os.environ.get("VELLUM_LLM_HAIKU") or DEFAULT_MODEL
        self.fallback = fallback or os.environ.get("VELLUM_LLM_SONNET") or FALLBACK_MODEL
        self._fixed_client = client            # para tests: objeto con messages.create
        self._sdk = None

    def _client(self):
        if self._fixed_client is not None:
            return self._fixed_client
        if self._sdk is None:
            import anthropic
            self._sdk = anthropic.Anthropic(max_retries=3, timeout=180)
        return self._sdk

    def ask(self, model: str, png: bytes, counts: list[int]) -> tuple[list[list[str]] | None, int, int]:
        content = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                "data": base64.b64encode(png).decode()}},
                   {"type": "text", "text": PROMPT.format(n=len(counts), counts=counts)}]
        r = self._client().messages.create(model=model, max_tokens=config.VISION_MAX_TOKENS,
                                           messages=[{"role": "user", "content": content}])
        text = "".join(getattr(b, "text", "") for b in r.content if getattr(b, "type", "") == "text")
        usage = getattr(r, "usage", None)
        return parse_rows(text, counts), getattr(usage, "input_tokens", 0) or 0, getattr(usage, "output_tokens", 0) or 0

    def read_table(self, page: pymupdf.Page, bbox, H: list[Seg], V: list[Seg],
                   guides: list[Seg] | None = None, anchors=None) -> TableRead:
        """Lee una tabla por trozos. Cada trozo se acepta solo si la respuesta tiene las filas y celdas de la rejilla.
        guides: columnas virtuales (lineas_raster.virtual_columns), ya incluidas en V; se pintan en la imagen para
        que el modelo vea la misma rejilla que se le cuenta.
        anchors: palabras [(texto, bbox)] del OCR y de la capa de texto, para ver si la respuesta corre filas."""
        res = TableRead()
        rows = grid_rows(H, V, bbox)
        if len(rows) < 2 or max(len(r.cells) for r in rows) < 2:
            return res
        x0, x1 = min(r.cells[0][0] for r in rows), max(r.cells[-1][1] for r in rows)   # sin el margen
        dpi = min(float(config.VISION_DPI), config.TILE_MAX_PX / max(x1 - x0, 1.0) * 72.0)
        zoom = dpi / 72.0
        models = [self.model, self.fallback] if dpi >= config.VISION_MIN_DPI else [self.fallback]
        for part in chunks(rows, config.TILE_MAX_PX / zoom - 8, config.VISION_MAX_ROWS):
            clip = pymupdf.Rect(x0 - 2, part[0].y0 - 2, x1 + 2, part[-1].y1 + 2) & page.rect
            pix = page.get_pixmap(clip=clip, matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY, alpha=False)
            ink = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
            scale = pix.width / clip.width
            mine = [g for g in guides or [] if clip.x0 <= g.pos <= clip.x1 and g.b > clip.y0 and g.a < clip.y1]
            if mine:
                from .lineas_raster import draw_guides
                img = draw_guides(ink, mine, clip, scale)
                pix = pymupdf.Pixmap(pymupdf.csGRAY, pix.width, pix.height, img.tobytes(), False)
            png = pix.tobytes("png")
            counts = [len(r.cells) for r in part]
            # Haiku primero. Si su respuesta cuadra pero corre texto en alguna fila, se pregunta también a Sonnet y
            # vale la que tenga menos filas malas; esas filas (y sus vecinas) se quedan con el OCR. Si son más del
            # 30 %, el trozo entero se queda con el OCR.
            best = None                                  # (filas a descartar, modelo, respuesta)
            for model in models:
                try:
                    got, tin, tout = self.ask(model, png, counts)
                except Exception:  # noqa: BLE001  (la API no responde: se prueba el siguiente)
                    got, tin, tout = None, 0, 0
                    time.sleep(1.0)
                res.calls += 1
                res.input_tokens += tin
                res.output_tokens += tout
                if got is None:
                    continue
                drop = rows_to_drop(misplaced(ink, scale, clip, part, got) | anchor_conflicts(part, got, anchors),
                                    len(part))
                if best is None or len(drop) < len(best[0]):
                    best = (drop, model, got)
                if not drop:
                    break
            if best is None or len(best[0]) > MAX_DROPPED * len(part):
                res.failed += 1
                if best is not None:
                    res.misplaced += len(best[0])
                continue
            drop, used, got = best
            res.misplaced += len(drop)
            run: list[Row] = []                          # zonas leídas: tramos de filas seguidas aceptadas
            for i, r in enumerate(part + [None]):
                if r is not None and i not in drop:
                    run.append(r)
                elif run:
                    res.areas.append((x0, run[0].y0, x1, run[-1].y1))
                    run = []
            res.models.append(used)
            for i, (r, texts) in enumerate(zip(part, got)):
                if i in drop:
                    continue
                for (cx0, cx1), text in zip(r.cells, texts):
                    if text.upper() == UNKNOWN:
                        res.unknown += 1
                    elif text:
                        res.cells.append(((cx0, r.y0, cx1, r.y1), text))
        return res


def session_error() -> str | None:
    """None si hay credenciales para llamar a los modelos (no hace ninguna llamada); si no, el motivo."""
    try:
        import anthropic
    except ImportError:
        return "falta el paquete anthropic (pip install -e '.[ia]')"
    try:
        anthropic.Anthropic()
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {e}"
    return None


def short_model(name: str) -> str:
    m = re.search(r"(haiku|sonnet|opus)", name or "")
    return m.group(1).capitalize() if m else (name or "?")

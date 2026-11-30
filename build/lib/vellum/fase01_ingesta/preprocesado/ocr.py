"""Motores de OCR para las rutas B y C.

- Azure Document Intelligence, modelo de maquetación `prebuilt-layout` (rutas B y C): texto con posición y
  confianza en cualquier orientación, y las tablas celda a celda. Se usa si hay clave en el entorno
  (AZURE_DI_ENDPOINT y AZURE_DI_KEY, del PDF de accesos del equipo). La clave nunca va al repositorio.
- Tesseract (local): el motor de reserva. Lee recortes de una línea (ruta B) y páginas enteras por recortes
  (ruta C). Es el que se usa si no hay clave o si Azure falla. Con el ejecutable `tesseract` si está instalado
  (apt install tesseract-ocr tesseract-ocr-spa); si no, con la librería `tesserocr` (su wheel trae Tesseract 5 dentro)
  y los idiomas de la carpeta `VELLUM_TESSDATA`, para entornos donde no se puede instalar con apt.

Todas las coordenadas salen en puntos, en el espacio de la página sin rotar (como el resto del preprocesado).
Ángulo del texto como en `paginas.RawSpan`: 0 horizontal, 90 de abajo arriba, 270 de arriba abajo.
"""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
import pymupdf

from .. import config


@dataclass
class OcrLine:
    """Una línea de texto leída por OCR, con sus palabras (para partir por celdas de tabla)."""
    text: str
    bbox: tuple[float, float, float, float]
    angle: float
    conf: float
    words: list[tuple[str, tuple[float, float, float, float], float]] = field(default_factory=list)  # (texto, caja, conf)


# ---------------------------------------------------------------- utilidades

def to_png(img: np.ndarray, path: Path) -> None:
    img = np.ascontiguousarray(img, dtype=np.uint8)
    pymupdf.Pixmap(pymupdf.csGRAY, img.shape[1], img.shape[0], img.tobytes(), False).save(path)


def render_gray(dl: pymupdf.DisplayList, clip, zoom: float, rotate: int = 0) -> np.ndarray:
    """Render en gris de una zona de la página. rotate: grados en sentido horario aplicados a la imagen."""
    pix = dl.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=pymupdf.Rect(clip), colorspace=pymupdf.csGRAY,
                        alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]
    k = {0: 0, 90: -1, 180: 2, 270: 1}[rotate % 360]
    return np.rot90(img, k) if k else img


def unrotate_box(box, rotate: int, h: int, w: int) -> tuple[float, float, float, float]:
    """Caja en píxeles de la imagen girada `rotate` grados (horario) → caja en la imagen original de h × w."""
    u0, v0, u1, v1 = box
    r = rotate % 360
    if r == 0:
        return u0, v0, u1, v1
    if r == 90:      # girada en sentido horario: (u, v) → (x = v, y = h - u)
        return v0, h - u1, v1, h - u0
    if r == 270:     # girada en sentido antihorario: (u, v) → (x = w - v, y = u)
        return w - v1, u0, w - v0, u1
    return w - u1, h - v1, w - u0, h - v0


def text_angle_for(rotate: int) -> float:
    """Ángulo del texto en la página si se lee horizontal en la imagen girada `rotate` grados en sentido horario."""
    return float({0: 0, 90: 90, 270: 270, 180: 180}[rotate % 360])


def overlap_ratio(a, b) -> float:
    """Intersección / área de la caja más pequeña."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return ix * iy / small if small > 0 else 0.0


_JUNK = re.compile(r"^[\W_]+$|^(.)\1{2,}$|^[|Il1!\[\]()/\\:;.,'`~_-]+$")


def plausible_word(text: str, conf: float) -> bool:
    """Descarta lo que Tesseract «lee» en las líneas del dibujo: barras, guiones, letras sueltas con poca confianza."""
    t = text.strip()
    if not t or _JUNK.match(t):
        return False
    alnum = sum(c.isalnum() for c in t)
    if alnum == 0:
        return False
    if alnum == 1:
        return conf >= 0.90 and (t[0].isdigit() or t[0].isupper() or len(t) > 1)
    if len(t) >= 3 and alnum / len(t) < 0.5:
        return False
    return conf >= config.OCR_MIN_CONF


# ---------------------------------------------------------------- Tesseract

def _langs_of(have: set[str]) -> str | None:
    langs = [l for l in ("eng", "spa") if l in have]
    return "+".join(langs) if langs else None


@lru_cache(maxsize=1)
def _cli_langs() -> str | None:
    if os.environ.get("VELLUM_TESSERACT", "").strip().lower() == "tesserocr":   # fuerza la librería aunque haya ejecutable
        return None
    exe = shutil.which("tesseract")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, timeout=30).stdout
    except Exception:  # noqa: BLE001
        return None
    return _langs_of({l.strip() for l in out.splitlines()[1:]})


def tessdata_dir() -> str | None:
    """Carpeta con los .traineddata para `tesserocr` (VELLUM_TESSDATA), con la barra final que pide Tesseract."""
    d = os.environ.get("VELLUM_TESSDATA", "").strip()
    return d.rstrip("/") + "/" if d and Path(d).is_dir() else None


@lru_cache(maxsize=1)
def _lib_langs() -> str | None:
    d = tessdata_dir()
    if not d:
        return None
    try:
        import tesserocr  # noqa: F401
    except ImportError:
        return None
    return _langs_of({p.stem for p in Path(d).glob("*.traineddata")})


def tesseract_langs() -> str | None:
    """Idiomas a usar (eng+spa si está el español), o None si no hay Tesseract (ni ejecutable ni tesserocr)."""
    return _cli_langs() or _lib_langs()


def parse_tsv(text: str, n: int) -> list[list[dict]]:
    """Palabras (nivel 5) de un TSV de Tesseract, repartidas por imagen (la columna 2 es la página, desde 1)."""
    per_image: list[list[dict]] = [[] for _ in range(n)]
    for line in text.splitlines():
        f = line.split("\t")
        if len(f) != 12 or f[0] != "5":     # nivel 5 = palabra
            continue
        page = int(f[1]) - 1
        if not 0 <= page < n:
            continue
        per_image[page].append({"block": int(f[2]), "par": int(f[3]), "line": int(f[4]), "word": int(f[5]),
                                "box": (int(f[6]), int(f[7]), int(f[6]) + int(f[8]), int(f[7]) + int(f[9])),
                                "conf": max(0.0, float(f[10])) / 100.0, "text": f[11]})
    return per_image


class Tesseract:
    source = "OCR_TESSERACT"

    def __init__(self, threads: int = 3, chunk: int = 120):
        self.langs = tesseract_langs()
        if not self.langs:
            raise RuntimeError("Tesseract no está instalado (apt install tesseract-ocr tesseract-ocr-spa, o "
                               "pip install tesserocr con VELLUM_TESSDATA apuntando a los .traineddata)")
        self.backend = "cli" if _cli_langs() else "tesserocr"
        self.threads = threads
        self.chunk = chunk

    # -- ejecución por lotes: un proceso lee una lista de imágenes (el modelo se carga una vez)
    def _run_list(self, pngs: list[Path], psm: int, workdir: Path, tag: str) -> list[list[dict]]:
        if self.backend == "tesserocr":
            return self._run_list_lib(pngs, psm)
        lst = workdir / f"{tag}.txt"
        lst.write_text("\n".join(str(p) for p in pngs) + "\n")
        env = dict(os.environ, OMP_THREAD_LIMIT="1")
        r = subprocess.run(["tesseract", str(lst), "stdout", "--psm", str(psm), "-l", self.langs, "tsv"],
                           capture_output=True, text=True, env=env, timeout=1800)
        return parse_tsv(r.stdout, len(pngs))

    def _run_list_lib(self, pngs: list[Path], psm: int) -> list[list[dict]]:
        """Lo mismo con tesserocr: un modelo cargado por lote (y por hilo) y el mismo TSV que el ejecutable."""
        os.environ.setdefault("OMP_THREAD_LIMIT", "1")
        import tesserocr

        rows = []
        with tesserocr.PyTessBaseAPI(path=tessdata_dir(), lang=self.langs, psm=psm) as api:
            for i, p in enumerate(pngs):
                api.SetImageFile(str(p))
                rows.append(api.GetTSVText(i) or "")
        return parse_tsv("\n".join(rows), len(pngs))

    def _run(self, pngs: list[Path], psm: int, workdir: Path) -> list[list[dict]]:
        # Reparto en tantos lotes como hilos (cada lote es un proceso de Tesseract), sin pasar de `chunk` imágenes.
        size = max(4, min(self.chunk, math.ceil(len(pngs) / self.threads)))
        chunks = [pngs[i:i + size] for i in range(0, len(pngs), size)]
        with ThreadPoolExecutor(max_workers=self.threads) as ex:
            parts = list(ex.map(lambda ic: self._run_list(ic[1], psm, workdir, f"l{ic[0]}"), enumerate(chunks)))
        return [img for part in parts for img in part]

    def read_crops(self, images: list[np.ndarray]) -> list[tuple[str, float]]:
        """Ruta B: lee recortes de una sola línea. Devuelve (texto, confianza media) por recorte."""
        if not images:
            return []
        with tempfile.TemporaryDirectory(prefix="vellum_ocr_") as tmp:
            tmpd = Path(tmp)
            pngs = []
            for i, img in enumerate(images):
                p = tmpd / f"c{i:05d}.png"
                to_png(img, p)
                pngs.append(p)
            rows = self._run(pngs, 7, tmpd)
        out = []
        for words in rows:
            words = sorted(words, key=lambda w: (w["line"], w["word"]))
            text = " ".join(w["text"] for w in words if w["text"].strip())
            confs = [w["conf"] for w in words if w["text"].strip()]
            out.append((text, sum(confs) / len(confs) if confs else 0.0))
        return out

    def read_page(self, page: pymupdf.Page, dl: pymupdf.DisplayList) -> list[OcrLine]:
        """Ruta C: página entera en recortes solapados, leída a 0°, 90° y 270° para coger también las cotas
        verticales. Se descarta la basura del dibujo y, donde dos lecturas se pisan, gana la de más confianza."""
        zoom = config.OCR_DPI / 72.0
        tile_pt = config.OCR_TILE_PX / zoom
        jobs = []   # (bbox del recorte, giro, alto, ancho)
        with tempfile.TemporaryDirectory(prefix="vellum_ocr_") as tmp:
            tmpd = Path(tmp)
            pngs = []
            for tb in ocr_grid(page.rect.width, page.rect.height, tile_pt, config.OCR_OVERLAP_PT):
                base = render_gray(dl, tb, zoom)
                if float((base < 160).mean()) < 0.0005:
                    continue
                h, w = base.shape
                for rot in (0, 90, 270):
                    p = tmpd / f"t{len(pngs):04d}.png"
                    to_png(np.rot90(base, {0: 0, 90: -1, 270: 1}[rot]) if rot else base, p)
                    pngs.append(p)
                    jobs.append((tb, rot, h, w))
            rows = self._run(pngs, 11, tmpd) if pngs else []
        cands = []   # (score, texto, caja pt, ángulo, conf, clave de línea)
        for idx, ((tb, rot, h, w), words) in enumerate(zip(jobs, rows)):
            for wd in words:
                if not plausible_word(wd["text"], wd["conf"]):
                    continue
                x0, y0, x1, y1 = unrotate_box(wd["box"], rot, h, w)
                box = (tb[0] + x0 / zoom, tb[1] + y0 / zoom, tb[0] + x1 / zoom, tb[1] + y1 / zoom)
                alnum = sum(c.isalnum() for c in wd["text"])
                cands.append((wd["conf"] * min(alnum, 8), wd["text"].strip(), box, text_angle_for(rot), wd["conf"],
                              (idx, wd["block"], wd["par"], wd["line"]), wd["word"]))
        return [ln for ln in group_lines(dedupe(cands)) if not isolated_junk(ln)]


def isolated_junk(line: OcrLine) -> bool:
    """Palabra suelta que Tesseract «lee» en las líneas o en los rayados del dibujo (ow, ey, NN, YY, SS): una
    línea de una sola palabra sin dígitos. Con hasta 3 letras se exige confianza 0,93 (RF, WN o EL. reales salen
    por encima de 0,95); más larga, 0,80. Las marcas (N9, L4) y las cotas llevan dígitos y no caen aquí."""
    if len(line.words) != 1:
        return False
    t = line.text.strip()
    if any(c.isdigit() for c in t):
        return False
    return line.conf < (0.93 if len(t) <= 3 else 0.80)


def ocr_grid(width: float, height: float, tile: float, overlap: float) -> list[tuple[float, float, float, float]]:
    def axis(total: float) -> list[tuple[float, float]]:
        if total <= tile:
            return [(0.0, total)]
        n = math.ceil((total - overlap) / (tile - overlap))
        step = (total - tile) / (n - 1)
        return [(i * step, i * step + tile) for i in range(n)]
    return [(x0, y0, x1, y1) for y0, y1 in axis(height) for x0, x1 in axis(width)]


def dedupe(cands: list[tuple]) -> list[tuple]:
    """Quita lecturas repetidas (solape de recortes, varias orientaciones): gana la de mayor puntuación."""
    kept: list[tuple] = []
    for c in sorted(cands, key=lambda c: -c[0]):
        if all(overlap_ratio(c[2], k[2]) < 0.4 for k in kept):
            kept.append(c)
    return kept


def group_lines(words: list[tuple]) -> list[OcrLine]:
    """Une en líneas las palabras que Tesseract leyó juntas y siguen contiguas tras quitar duplicados."""
    by_line: dict[tuple, list[tuple]] = {}
    for w in words:
        by_line.setdefault(w[5], []).append(w)
    out: list[OcrLine] = []
    for ws in by_line.values():
        ws.sort(key=lambda w: w[6])
        cur: list[tuple] = []
        for w in ws:
            if cur:
                prev = cur[-1]
                if w[3] in (90.0, 270.0):
                    hgt = prev[2][2] - prev[2][0]
                    gap = max(w[2][1] - prev[2][3], prev[2][1] - w[2][3])
                else:
                    hgt = prev[2][3] - prev[2][1]
                    gap = w[2][0] - prev[2][2]
                if gap > 2.0 * hgt:
                    out.append(_line(cur))
                    cur = []
            cur.append(w)
        if cur:
            out.append(_line(cur))
    return out


def _line(ws: list[tuple]) -> OcrLine:
    if ws[0][3] == 90.0:          # de abajo arriba: el orden de lectura va de y grande a y pequeña
        ws = sorted(ws, key=lambda w: -w[2][3])
    elif ws[0][3] == 270.0:
        ws = sorted(ws, key=lambda w: w[2][1])
    box = (min(w[2][0] for w in ws), min(w[2][1] for w in ws), max(w[2][2] for w in ws), max(w[2][3] for w in ws))
    conf = sum(w[4] for w in ws) / len(ws)
    return OcrLine(" ".join(w[1] for w in ws), box, ws[0][3], round(conf, 3), [(w[1], w[2], w[4]) for w in ws])


def subtract(lines: list[OcrLine], covered: list[tuple]) -> list[OcrLine]:
    """Quita de las líneas de OCR las palabras que ya están en la capa de texto legible (cajas `covered`) y parte
    cada línea en tramos contiguos de lo que queda."""
    out = []
    for ln in lines:
        run: list[tuple] = []
        for w in ln.words:
            if any(overlap_ratio(w[1], b) > 0.3 for b in covered):
                if run:
                    out.append(_rebuild(run, ln.angle))
                run = []
            else:
                run.append(w)
        if run:
            out.append(_rebuild(run, ln.angle))
    return out


def _rebuild(words: list[tuple], angle: float) -> OcrLine:
    box = (min(w[1][0] for w in words), min(w[1][1] for w in words), max(w[1][2] for w in words),
           max(w[1][3] for w in words))
    return OcrLine(" ".join(w[0] for w in words), box, angle, round(sum(w[2] for w in words) / len(words), 3),
                   list(words))


# ---------------------------------------------------------------- Azure Document Intelligence (maquetación)

@dataclass
class LayoutCell:
    row: int
    col: int
    row_span: int
    col_span: int
    kind: str                                   # content · columnHeader · rowHeader · stubHead · description
    text: str
    bbox: tuple[float, float, float, float] | None


@dataclass
class LayoutTable:
    """Tabla tal como la devuelve el modelo de maquetación: filas, columnas y celdas con su caja, en puntos."""
    bbox: tuple[float, float, float, float]
    n_rows: int
    n_cols: int
    cells: list[LayoutCell]


@dataclass
class PageLayout:
    lines: list[OcrLine]
    tables: list[LayoutTable]
    sent_as: str = ""                           # cómo se envió la página («png a 300 ppp»)
    words_dropped: int = 0                      # palabras descartadas por confianza baja o por ser basura


class AzureLayout:
    """Modelo de maquetación de Document Intelligence (`prebuilt-layout`): texto con su posición y su confianza,
    en cualquier orientación, y además las tablas celda a celda. Sirve a las dos rutas:

    - ruta C y páginas mixtas: `read_page` da las líneas de la página y `tables` sus tablas;
    - ruta B: `read_units` da la lectura de cada tramo escrito en una fuente rota, con la que se vota la tabla
      código → letra (antes eran cientos de recortes leídos uno a uno con Tesseract).

    Una página es una sola llamada: el resultado se guarda y lo comparten las dos rutas.

    La página se envía siempre como imagen, nunca como PDF: en un PDF con texto, Document Intelligence devuelve la
    capa de texto tal cual (justo la que está rota o en trazos) en vez de leer el dibujo, y además no admite páginas
    de más de 17 pulgadas, que es menos que un A2. La imagen va a `config.AZURE_DPI`, o a menos si la hoja no cabe
    en los 10 000 px del servicio (un A0 queda a unos 210 ppp).

    Credenciales: AZURE_DI_ENDPOINT y AZURE_DI_KEY en el entorno (nunca en el repositorio). Opcionales:
    AZURE_DI_API_VERSION y AZURE_DI_FEATURES (por defecto `ocrHighResolution`, pensado para planos con letra
    pequeña; si el recurso no lo admite, se reintenta sin él)."""
    source = "AZURE_DI"
    model = "prebuilt-layout"

    def __init__(self, endpoint: str, key: str, api_version: str | None = None, features: str | None = None,
                 dpi: int | None = None, timeout: float = 300.0, session=None):
        if session is None:
            import requests
            session = requests
        self._rq = session
        self.endpoint = endpoint.rstrip("/")
        self.key = key
        self.api_version = api_version or os.environ.get("AZURE_DI_API_VERSION", "2024-11-30")
        feats = os.environ.get("AZURE_DI_FEATURES", "ocrHighResolution") if features is None else features
        self.features = [f.strip() for f in feats.split(",") if f.strip()]
        self.dpi = dpi or config.AZURE_DPI
        self.timeout = timeout
        self.legacy = False          # recurso antiguo (Form Recognizer): otra ruta y otra versión de la API
        self.calls = 0
        self._cache: dict[tuple, PageLayout] = {}

    # -- llamada
    def _url(self) -> str:
        base, version = ("formrecognizer", "2023-07-31") if self.legacy else ("documentintelligence", self.api_version)
        url = f"{self.endpoint}/{base}/documentModels/{self.model}:analyze?api-version={version}"
        return url + ("&features=" + ",".join(self.features) if self.features else "")

    def analyze(self, data: bytes, content_type: str = "image/png") -> dict:
        """Envía un documento y espera el resultado (`analyzeResult`). Reintenta si el servicio pide esperar."""
        rq, head = self._rq, {"Ocp-Apim-Subscription-Key": self.key}
        op = None
        for attempt in range(8):
            r = rq.post(self._url(), data=data, timeout=180, headers={**head, "Content-Type": content_type})
            if r.status_code == 202:
                op = r.headers["Operation-Location"]
                break
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(min(2.0 ** attempt, 30.0))
            elif r.status_code == 404 and not self.legacy:
                self.legacy = True
            elif r.status_code == 400 and self.features and "feature" in r.text.lower():
                self.features = []
            else:
                raise RuntimeError(f"Document Intelligence respondió {r.status_code}: {r.text[:300]}")
        if op is None:
            raise RuntimeError("Document Intelligence no aceptó la página tras varios intentos")
        self.calls += 1
        start, wait = time.time(), 1.0
        while time.time() - start < self.timeout:
            time.sleep(wait)
            g = rq.get(op, headers=head, timeout=60)
            if g.status_code == 429 or g.status_code >= 500:
                wait = min(wait * 2, 15)
                continue
            body = g.json()
            status = body.get("status")
            if status == "succeeded":
                return body["analyzeResult"]
            if status == "failed":
                raise RuntimeError(f"Document Intelligence falló: {str(body.get('error'))[:300]}")
            wait = min(wait * 1.5, 5)
        raise TimeoutError("Document Intelligence no terminó a tiempo")

    def payload(self, page: pymupdf.Page) -> tuple[bytes, str, str]:
        """La página como PNG en gris, a la mayor resolución que admite el servicio."""
        zoom = min(self.dpi / 72.0, config.AZURE_MAX_PX / max(page.rect.width, page.rect.height))
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY, alpha=False)
        return pix.tobytes("png"), "image/png", f"png a {round(zoom * 72)} ppp"

    # -- una página
    def layout(self, page: pymupdf.Page, dl: pymupdf.DisplayList | None = None) -> PageLayout:
        key = (page.parent.name, page.number)
        if key not in self._cache:
            data, ctype, how = self.payload(page)
            pl = layout_from_di(self.analyze(data, ctype), page.rect.width, page.rect.height)
            pl.sent_as = how
            self._cache[key] = pl
        return self._cache[key]

    def cached(self, page: pymupdf.Page) -> PageLayout | None:
        """La maquetación de la página si ya se pidió (no hace ninguna llamada)."""
        return self._cache.get((page.parent.name, page.number))

    def read_page(self, page: pymupdf.Page, dl: pymupdf.DisplayList | None = None) -> list[OcrLine]:
        return self.layout(page).lines

    def tables(self, page: pymupdf.Page) -> list[LayoutTable]:
        return self.layout(page).tables

    # -- ruta B
    def read_units(self, doc: pymupdf.Document, units: list) -> list[tuple[str, float]]:
        """Lectura de cada tramo de una fuente rota (`fontfix.Unit`): las palabras de la maquetación que caen en
        su caja, en el orden de lectura del tramo. Devuelve (texto, confianza media); ("", 0.0) si no hay nada."""
        words_of: dict[int, list[tuple]] = {}
        out = []
        for u in units:
            if u.page not in words_of:
                words_of[u.page] = [w for ln in self.layout(doc[u.page]).lines for w in ln.words]
            out.append(unit_read(u.bbox, u.rotate, words_of[u.page]))
        return out


AzureDI = AzureLayout      # nombre anterior (cuando solo se usaba prebuilt-read en la ruta C)


def unit_read(bbox, rotate: int, words: list[tuple]) -> tuple[str, float]:
    """Palabras (texto, caja, confianza) que caen en la caja de un tramo, ordenadas según se lee el tramo.
    rotate: giro horario que deja el texto horizontal (0 normal, 90 de abajo arriba, 270 de arriba abajo)."""
    x0, y0, x1, y1 = bbox
    pad = 0.15 * min(x1 - x0, y1 - y0)           # la caja de las letras es más justa que la del OCR
    box = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
    hits = [w for w in words if overlap_ratio(w[1], box) >= 0.5]
    if not hits:
        return "", 0.0
    order = {0: lambda w: w[1][0], 90: lambda w: -w[1][3], 270: lambda w: w[1][1], 180: lambda w: -w[1][2]}
    hits.sort(key=order[rotate % 360])
    return " ".join(w[0] for w in hits), sum(w[2] for w in hits) / len(hits)


def layout_from_di(result: dict, width_pt: float, height_pt: float) -> PageLayout:
    """analyzeResult de una página → líneas limpias y tablas, en puntos."""
    pages = result.get("pages") or []
    if not pages:
        return PageLayout([], [])
    pg = pages[0]
    lines, dropped = clean_di_lines(lines_from_di(pg, width_pt, height_pt))
    return PageLayout(lines, tables_from_di(result.get("tables") or [], pg, width_pt, height_pt), words_dropped=dropped)


def clean_di_lines(lines: list[OcrLine]) -> tuple[list[OcrLine], int]:
    """Quita las palabras con confianza muy baja y los signos sueltos que el OCR ve en las líneas del dibujo.
    A diferencia del filtro de Tesseract, no descarta palabras cortas sin dígitos (R.F., W.N., XS): el modelo de
    Azure no las inventa y son justo las que rellenan las tablas de boquillas."""
    out, dropped = [], 0
    for ln in lines:
        keep = [w for w in ln.words if w[2] >= config.AZURE_MIN_CONF and not _JUNK.match(w[0].strip() or "-")]
        dropped += len(ln.words) - len(keep)
        if not keep:
            continue
        out.append(ln if len(keep) == len(ln.words) else _rebuild(keep, ln.angle))
    return out, dropped


def tables_from_di(tables: list[dict], pg: dict, width_pt: float, height_pt: float) -> list[LayoutTable]:
    sx = width_pt / pg["width"] if pg.get("width") else 72.0
    sy = height_pt / pg["height"] if pg.get("height") else 72.0

    def box_of(regions) -> tuple | None:
        polys = [r["polygon"] for r in regions or [] if r.get("polygon")]
        if not polys:
            return None
        xs = [v for p in polys for v in p[0::2]]
        ys = [v for p in polys for v in p[1::2]]
        return (min(xs) * sx, min(ys) * sy, max(xs) * sx, max(ys) * sy)

    out = []
    for t in tables:
        cells = [LayoutCell(c.get("rowIndex", 0), c.get("columnIndex", 0), c.get("rowSpan", 1) or 1,
                            c.get("columnSpan", 1) or 1, c.get("kind", "content"), c.get("content", "") or "",
                            box_of(c.get("boundingRegions"))) for c in t.get("cells") or []]
        boxes = [c.bbox for c in cells if c.bbox]
        bbox = box_of(t.get("boundingRegions")) or (
            (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
            if boxes else None)
        if bbox is None:
            continue
        out.append(LayoutTable(bbox, t.get("rowCount", 0), t.get("columnCount", 0), cells))
    return out


def lines_from_di(pg: dict, width_pt: float, height_pt: float) -> list[OcrLine]:
    """Página de un analyzeResult → líneas con palabras, en puntos."""
    sx = width_pt / pg["width"] if pg.get("width") else 72.0
    sy = height_pt / pg["height"] if pg.get("height") else 72.0

    def box_of(poly):
        xs, ys = poly[0::2], poly[1::2]
        return (min(xs) * sx, min(ys) * sy, max(xs) * sx, max(ys) * sy)

    def angle_of(poly):
        dx, dy = (poly[2] - poly[0]) * sx, (poly[3] - poly[1]) * sy
        return round(math.degrees(math.atan2(-dy, dx)) % 360, 1)

    words = sorted(pg.get("words") or [], key=lambda w: w["span"]["offset"])
    out = []
    for ln in pg.get("lines") or []:
        spans = ln.get("spans") or []
        ws = [w for w in words if any(s["offset"] <= w["span"]["offset"] < s["offset"] + s["length"] for s in spans)]
        if not ws:
            continue
        conf = sum(w.get("confidence", 0) for w in ws) / len(ws)
        out.append(OcrLine(ln["content"], box_of(ln["polygon"]), angle_of(ln["polygon"]), round(conf, 3),
                           [(w["content"], box_of(w["polygon"]), w.get("confidence", 0.0)) for w in ws]))
    return out


# ---------------------------------------------------------------- elección del motor

def azure_credentials() -> tuple[str | None, str | None]:
    return os.environ.get("AZURE_DI_ENDPOINT"), os.environ.get("AZURE_DI_KEY")


def make_engine(name: str = "auto"):
    """auto: Document Intelligence si hay clave en el entorno; si no, Tesseract; si no hay ninguno, None."""
    name = (name or "auto").lower()
    if name == "none":
        return None
    endpoint, key = azure_credentials()
    if name in ("azure", "azure_di") or (name == "auto" and endpoint and key):
        if not (endpoint and key):
            raise RuntimeError("Faltan AZURE_DI_ENDPOINT y AZURE_DI_KEY en el entorno")
        return AzureLayout(endpoint, key)
    if tesseract_langs():
        return Tesseract()
    if name == "tesseract":
        raise RuntimeError("Tesseract no está instalado (apt install tesseract-ocr tesseract-ocr-spa)")
    return None


def crop_reader():
    """Lector de recortes de una línea (ruta B sin Azure, y reserva si Azure falla): siempre Tesseract."""
    return Tesseract() if tesseract_langs() else None

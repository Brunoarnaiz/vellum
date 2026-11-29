"""Preprocesado de un documento PDF: paso 1a (medir) y 1b (evidencia) → filas de las seis tablas silver.

Rutas de cada página (las decide la medición, columna `route`):
  A · PDF_TEXT      texto bueno: la capa de texto tal cual.
  B · FONT_MAP_FIX  texto ilegible por fuentes sin tabla Unicode: se traduce con una tabla código → carácter
                    aprendida con OCR (fuentes.py). Si la página no queda legible, pasa a C.
  C · OCR           texto en trazos o página escaneada: OCR de la página entera (ocr.py).
  MIXED             A donde hay capa de texto y C en el resto (tablas pegadas como imagen, rótulos en trazos).
El OCR solo añade lo que la capa de texto legible no tiene. Los recortes se generan siempre.
"""

from __future__ import annotations

import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pymupdf

from .. import config
from .. import tablas as T
from . import fuentes, lineas_raster, ocr, vision
from . import paginas as P
from . import regiones as R
from .texto import garbled_ratio, languages_of, number_format_of, numeric_and_unit, token_kind

SEVERITY = {"TEXT_OK": 0, "MIXED": 1, "TEXT_GARBLED": 2, "TEXT_OUTLINED": 3, "RASTER_ONLY": 4}


@dataclass
class DocResult:
    doc_id: str
    pages: list[dict] = field(default_factory=list)
    regions: list[dict] = field(default_factory=list)
    tiles: list[dict] = field(default_factory=list)
    spans: list[dict] = field(default_factory=list)
    tables: list[dict] = field(default_factory=list)
    cells: list[dict] = field(default_factory=list)
    images: list[tuple[str, str]] = field(default_factory=list)   # (ruta local, clave en el bucket pages)
    doc_update: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)                # avisos para la consola (rutas B y C)
    error: str | None = None
    vision_calls: int = 0                                         # llamadas al modelo con visión (tablas)
    vision_tokens: tuple[int, int] = (0, 0)                       # tokens de entrada y de salida de esas llamadas


NUL_VISIBLE = "\u2400"   # ␀: el carácter nulo de un texto se guarda así


def sin_nul(v):
    """Cambia el carácter nulo por ␀ en todas las cadenas de una fila (también dentro de listas y diccionarios).

    Postgres no admite U+0000 en text ni en jsonb, y algunas fuentes Type3 rotas lo usan como código de letra: sale
    en ``text_raw`` (los códigos tal como vienen, antes de reparar) y en su copia de ``original_span``. Se sustituye
    en el origen, y no al escribir, para que el almacén local y Supabase guarden lo mismo. ␀ sigue diciendo qué había."""
    if isinstance(v, str):
        return v.replace("\x00", NUL_VISIBLE) if "\x00" in v else v
    if isinstance(v, dict):
        return {k: sin_nul(x) for k, x in v.items()}
    if isinstance(v, list):
        return [sin_nul(x) for x in v]
    if type(v) is tuple:
        return tuple(sin_nul(x) for x in v)
    return v


def bbox_struct(b) -> dict:
    return {"x0": round(float(b[0]), 2), "y0": round(float(b[1]), 2), "x1": round(float(b[2]), 2), "y1": round(float(b[3]), 2)}


def effective_size(s: P.RawSpan) -> float:
    """Tamaño de letra visible: algunos PDF declaran tamaños diminutos y escalan con una matriz."""
    x0, y0, x1, y1 = s.bbox
    h = (y1 - y0) if round(s.angle / 90) % 2 == 0 else (x1 - x0)
    return round(s.size if s.size >= 0.5 * h / 1.2 else h / 1.2, 2)


ALERT_REASON = {
    "FONT_MAP_FIX": "texto reparado de fuentes rotas (ruta B)",
    "OCR": "texto leído por OCR (ruta C)",
    "MIXED": "parte del texto leído por OCR (página mixta)",
}


def _page_ranges(nums: list[int]) -> str:
    """[1, 2, 3, 7] → «p1-3, p7»."""
    out, start, prev = [], None, None
    for n in sorted(nums):
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append(f"p{start}" if start == prev else f"p{start}-{prev}")
            start = prev = n
    if start is not None:
        out.append(f"p{start}" if start == prev else f"p{start}-{prev}")
    return ", ".join(out)


def data_alert(page_routes: list[tuple[int, str]]) -> dict:
    """Alerta del documento: páginas que no entraron por la ruta A y aviso legible. El documento sigue el proceso."""
    by_route: dict[str, list[int]] = {}
    for pno, route in page_routes:
        if route != "PDF_TEXT":
            by_route.setdefault(route, []).append(pno)
    pages = sorted(p for ps in by_route.values() for p in ps)
    if not pages:
        return {"data_alert": False, "data_alert_pages": None, "data_alert_detail": None}
    parts = [f"{_page_ranges(by_route[r])} {ALERT_REASON.get(r, r)}" for r in ("FONT_MAP_FIX", "OCR", "MIXED") if r in by_route]
    parts += [f"{_page_ranges(ps)} ruta {r}" for r, ps in by_route.items() if r not in ALERT_REASON]
    return {"data_alert": True, "data_alert_pages": pages,
            "data_alert_detail": "Datos no garantizados: " + " · ".join(parts)
                                 + ". Sigue el proceso; contrastar esos valores con el plano."}


def _legible_pdf(fixed: list, vis: list) -> list:
    """Fragmentos visibles y legibles de la capa de texto del PDF (sin símbolos sueltos)."""
    return [s for s, v in zip(fixed, vis) if v and s.text.strip() and fuentes.is_legible(s) and not fuentes.is_symbol_span(s)]


def read_tables_with_vision(page, drawings, is_drawing: bool, fixed: list, vis: list, ocr_spans: list, reader,
                            pno: int, res: DocResult, guides: list | None = None) -> list:
    """Sustituye el texto de OCR de las tablas con rejilla por la lectura de un modelo con visión.

    Las tablas se localizan con el detector de siempre, usando el texto que ya hay. Solo se leen las que tienen
    texto de OCR dentro. De cada una vuelve un texto por celda: entra como un fragmento colocado en la caja de su
    celda (`source = CLAUDE_VISION`), salvo en las celdas que ya tienen texto bueno del PDF, que se respeta. El
    OCR de las zonas leídas se retira. Después el preprocesado sigue igual, con ese texto."""
    def center(b):
        return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2

    def inside(pt, b):
        return b[0] <= pt[0] <= b[2] and b[1] <= pt[1] <= b[3]

    pdf_ok = _legible_pdf(fixed, vis)
    words = [{"text": w, "bbox": b, "angle": s.angle} for s in pdf_ok + ocr_spans for w, b in s.words()]
    tables = T.detect_tables(drawings, words, page.rect.width, page.rect.height, is_drawing)
    if not tables:
        return ocr_spans
    H, V = T.extract_segments(drawings)
    pdf_centers = [center(s.bbox) for s in pdf_ok]
    done: list[tuple] = []
    for t in sorted(tables, key=lambda t: -(t.bbox[2] - t.bbox[0]) * (t.bbox[3] - t.bbox[1])):
        if any(inside(center(t.bbox), a) for a in done):        # tabla dentro de otra ya leída
            continue
        if not any(inside(center(s.bbox), t.bbox) for s in ocr_spans):
            continue                                             # todo su texto es del PDF: no hay nada que mejorar
        read = reader.read_table(page, t.bbox, H, V, guides=guides,
                                 anchors=[(w["text"], w["bbox"]) for w in words])
        res.vision_calls += read.calls
        res.vision_tokens = (res.vision_tokens[0] + read.input_tokens, res.vision_tokens[1] + read.output_tokens)
        if not read.areas:
            if read.calls:
                res.notes.append(f"p{pno}: tabla en {tuple(round(v) for v in t.bbox)}: la lectura con visión no "
                                 "cuadra con la rejilla; se queda con el OCR")
            continue
        done.extend(read.areas)
        new = []
        for box, text in read.cells:
            if any(inside(c, box) for c in pdf_centers):
                continue
            b = (box[0] + 1.0, box[1] + 0.8, box[2] - 1.0, box[3] - 0.8)
            # El texto entero de la celda va como una sola «palabra» con la caja de la celda: el modelo no da la
            # posición de cada palabra, y repartirlas a ojo las llevaría a columnas vecinas.
            new.append(P.RawSpan(text, b, 0.0, 0.0, 0, False, [(text, b)], None, None, vision.SOURCE, "OCR", None))
        ocr_spans = [s for s in ocr_spans if not any(inside(center(s.bbox), a) for a in read.areas)] + new
        used = ", ".join(f"{n} con {m}" for m, n in sorted(
            {vision.short_model(m): read.models.count(m) for m in set(read.models)}.items()))
        res.notes.append(f"p{pno}: tabla leída con visión: {len(read.models)} trozos ({used}), {len(new)} celdas con "
                         f"texto, {read.unknown} sin leer (UNKNOWN)"
                         + (f", {read.failed} trozos se quedan con el OCR" if read.failed else "")
                         + (f", {read.misplaced} filas con texto corrido de celda o de fila se quedan con el OCR"
                            if read.misplaced else ""))
    return ocr_spans


def ocr_span(line: ocr.OcrLine, source: str) -> P.RawSpan:
    """Línea de OCR → fragmento, con cajas por letra aproximadas para partirla por palabras o celdas."""
    chars: list = []
    for i, (t, b, _) in enumerate(line.words):
        if i:
            chars.append((" ", b))
        chars.extend(P.even_chars(t, b, line.angle))
    return P.RawSpan(line.text, line.bbox, line.angle, 0.0, 0, False, chars, None, None, source, "OCR", line.conf)


def process_document(doc: dict, local_pdf: str, out_dir: str, derived_root: str, with_tiles: bool = True,
                     ocr_engine: str = "auto", table_vision: str = "none", table_reader=None) -> DocResult:
    """doc: fila de documents (doc_id, tag, rev, doc_type_hint). Devuelve todas las filas, sin tocar el almacén.
    out_dir: carpeta local donde se dejan las imágenes antes de subirlas.
    derived_root: prefijo de las imágenes en el bucket pages (overview_path e image_path guardan la clave entera).
    ocr_engine: auto (Document Intelligence si hay clave, si no Tesseract) · tesseract · azure · none.
    table_vision: haiku (las tablas de las rutas C y mixta se leen con visión; ver vision.py) · none.
    table_reader: lector ya construido (para tests); si no, se crea uno cuando hace falta."""
    res = DocResult(doc_id=doc["doc_id"])
    try:
        _process(doc, Path(local_pdf), Path(out_dir), derived_root, with_tiles, ocr_engine, res,
                 table_vision, table_reader)
        for attr in ("pages", "regions", "tiles", "spans", "tables", "cells"):
            setattr(res, attr, [sin_nul(r) for r in getattr(res, attr)])
        res.doc_update = sin_nul(res.doc_update)
    except Exception as e:  # el documento queda FAILED con el error; el resto del lote sigue
        # Nada a medias: las filas de las páginas que sí se procesaron se descartan (si no, quedarían huérfanas en
        # silver, sin su página, y se duplicarían en cada relanzamiento).
        res.pages, res.regions, res.tiles, res.spans, res.tables, res.cells, res.images = [], [], [], [], [], [], []
        res.error = f"{type(e).__name__}: {e}"
        res.doc_update = {"doc_id": doc["doc_id"], "ingest_status": "FAILED", "ingest_error": res.error[:2000] + "\n" + traceback.format_exc()[-1500:]}
    return res


def _process(doc: dict, pdf: Path, out_dir: Path, derived_root: str, with_tiles: bool, ocr_engine: str,
             res: DocResult, table_vision: str = "none", table_reader=None) -> None:
    doc_id, tag, rev = doc["doc_id"], doc.get("tag"), doc.get("rev")
    rev = int(rev) if rev not in (None, "") else None
    hint = doc.get("doc_type_hint") or "OTHER"
    is_drawing = hint not in ("DATASHEET",)
    now = datetime.now(timezone.utc)
    ver = config.PREPROC_VERSION
    all_legible_text: list[str] = []
    worst = "TEXT_OK"
    engine, engine_error = None, None
    page_routes: list[tuple[int, str]] = []
    with pymupdf.open(pdf) as d:
        n_pages = d.page_count

        # ---- pasada previa: fragmentos de todas las páginas y, si hay fuentes rotas, la tabla de la ruta B
        declared, raw_by_page = [], []
        for page in d:
            declared.append(page.rotation)
            if page.rotation:
                page.set_rotation(0)
            raw_by_page.append(P.extract_spans(page))
        # Lector de la ruta B: el modelo de maquetación de Azure si hay clave (el mismo motor sirve después a la
        # ruta C, con la página ya leída); si no, Tesseract por recortes.
        reader = None
        if ocr_engine != "none":
            try:
                engine = ocr.make_engine(ocr_engine)
            except Exception as e:  # noqa: BLE001
                engine_error = f"{type(e).__name__}: {e}"
                res.notes.append(f"OCR no disponible: {engine_error}")
            reader = engine if isinstance(engine, ocr.AzureLayout) else ocr.crop_reader()
        fix = fuentes.learn(d, raw_by_page, reader)
        if fix:
            res.notes.extend(fix.notes)
            res.notes.append("ruta B: " + (fix.summary() if fix.maps else "sin OCR para aprender la tabla"))
        fixed_by_page = [[fix.apply(s) for s in raws] if fix else raws for raws in raw_by_page]
        nf = number_format_of([" ".join(s.text for s in fs if fuentes.is_legible(s)) for fs in fixed_by_page])

        for page in d:
            pno = page.number + 1
            page_id = f"{doc_id}_p{pno:03d}_{ver}"
            rect = page.rect
            area = rect.width * rect.height

            # ---- 1a: medir con el texto tal como viene en el PDF
            raw = raw_by_page[page.number]
            img, scale = P.analysis_image(page)
            rasters = P.raster_rects(page)
            vis = P.visibility(raw, img, scale, rasters, rect)
            drawings = page.get_drawings()
            visible_raw = [s for s, v in zip(raw, vis) if v]
            texts = [s.text for s in visible_raw]
            n_chars = sum(len(t.replace(" ", "")) for t in texts)
            garb, n_words = garbled_ratio([fuentes.quality_text(s) for s in visible_raw])
            raster_cov = P.union_area(rasters, rect)
            free_rasters = [r for r in rasters
                            if sum(len(s.text) for s in visible_raw
                                   if pymupdf.Point((s.bbox[0] + s.bbox[2]) / 2, (s.bbox[1] + s.bbox[3]) / 2) in r) < 20]
            text_free = P.union_area(free_rasters, rect)
            blobs, uncovered = P.uncovered_glyphs(img, scale, [s.bbox for s in visible_raw])
            ink = float((img < 200).mean())
            quality, route = P.text_quality(n_chars, garb, raster_cov, blobs, uncovered, text_free, ink)
            if SEVERITY[quality] > SEVERITY[worst]:
                worst = quality

            # ---- ruta B: ¿quedó legible la página?
            fixed = fixed_by_page[page.number]
            if route == "FONT_MAP_FIX":
                after, _ = garbled_ratio([fuentes.quality_text(s) for s, v in zip(fixed, vis) if v])
                if not (fix and fix.maps) or after >= config.FONTFIX_PAGE_OK:
                    route = "OCR"
                    res.notes.append(f"p{pno}: ruta B insuficiente ({after:.0%} ilegible), pasa a OCR")

            # ---- ruta C: OCR de la página; solo entra lo que la capa de texto legible no tiene
            ocr_spans: list[P.RawSpan] = []
            if route in ("OCR", "MIXED") and ocr_engine != "none" and engine_error is None:
                if engine is not None:
                    lines, src = None, engine.source
                    try:
                        lines = engine.read_page(page, page.get_displaylist())
                    except Exception as e:  # noqa: BLE001
                        res.notes.append(f"p{pno}: OCR falló: {type(e).__name__}: {e}"[:300])
                        backup = ocr.crop_reader() if isinstance(engine, ocr.AzureLayout) else None
                        if backup is not None:     # Azure no respondió: la página se lee con Tesseract
                            try:
                                lines, src = backup.read_page(page, page.get_displaylist()), backup.source
                                res.notes.append(f"p{pno}: leída con Tesseract en su lugar")
                            except Exception as e2:  # noqa: BLE001
                                res.notes.append(f"p{pno}: Tesseract también falló: {type(e2).__name__}: {e2}"[:300])
                    if lines is not None:
                        covered = [s.bbox for s, v in zip(fixed, vis)
                                   if v and s.text.strip() and fuentes.is_legible(s) and not fuentes.is_symbol_span(s)]
                        ocr_spans = [ocr_span(ln, src) for ln in ocr.subtract(lines, covered)]
                elif engine_error is None:
                    res.notes.append(f"p{pno}: ruta {route} sin motor de OCR")

            # ---- líneas de tabla dentro de las imágenes (rutas C y mixta): hojas escaneadas o montadas con
            # imágenes no tienen la rejilla en vectorial. Se sacan de la imagen y, en las bandas con rayas de fila
            # y sin columnas, se ponen columnas virtuales donde el texto no pasa (lineas_raster.py).
            table_drawings, guides = drawings, []
            if route in ("OCR", "MIXED") and rasters:
                rh, rv = lineas_raster.raster_segments(page, rasters)
                if rh or rv:
                    page_words = [{"text": w, "bbox": b} for s in _legible_pdf(fixed, vis) + ocr_spans
                                  for w, b in s.words()]
                    _, all_v = T.extract_segments(drawings + lineas_raster.as_drawings([], rv))
                    guides = lineas_raster.virtual_columns(T.extract_segments(lineas_raster.as_drawings(rh, []))[0],
                                                          all_v, page_words)
                    table_drawings = drawings + lineas_raster.as_drawings(rh, rv + guides)
                    res.notes.append(f"p{pno}: rejilla sacada de la imagen: {len(rh)} líneas horizontales, "
                                     f"{len(rv)} verticales" + (f" y {len(guides)} columnas virtuales" if guides else ""))

            # ---- tablas con visión: en las rutas C y mixta, el texto de OCR de cada tabla con rejilla se sustituye
            # por la lectura celda a celda de un modelo con visión. Azure ya trae sus propias tablas.
            if (route in ("OCR", "MIXED") and ocr_spans and not isinstance(engine, ocr.AzureLayout)
                    and (table_reader is not None or table_vision == "haiku")):
                try:
                    table_reader = table_reader or vision.TableVision()
                    ocr_spans = read_tables_with_vision(page, table_drawings, is_drawing, fixed, vis, ocr_spans,
                                                        table_reader, pno, res, guides)
                except Exception as e:  # noqa: BLE001  (sin visión, la página se queda con su OCR)
                    res.notes.append(f"p{pno}: lectura de tablas con visión falló: {type(e).__name__}: {e}"[:300])

            page_routes.append((pno, route))
            spans_all = fixed + ocr_spans
            vis_all = list(vis) + [True] * len(ocr_spans)
            visible = [s for s, v in zip(spans_all, vis_all) if v]
            legible = [fuentes.is_legible(s) and not fuentes.is_symbol_span(s) for s in visible]
            legible_texts = [s.text for s, ok in zip(visible, legible) if ok]
            all_legible_text.extend(legible_texts)

            # ---- palabras legibles (para tablas) y tablas
            words, word_span = [], []
            for si, (s, ok) in enumerate(zip(visible, legible)):
                if not ok:
                    continue
                for w, b in s.words():
                    words.append({"text": w, "bbox": b, "angle": s.angle})
                    word_span.append(si)
            tables = T.detect_tables(table_drawings, words, rect.width, rect.height, is_drawing)
            span_dicts = [{"text": s.text if ok else "", "bbox": s.bbox, "angle": s.angle,
                           "size": effective_size(s) if s.source == "PDF_TEXT" else (s.bbox[3] - s.bbox[1]) / 1.2}
                          for s, ok in zip(visible, legible)]
            for t in tables:
                T.finish_table(t, R.title_above(t.bbox, span_dicts))
            # Tablas del modelo de maquetación (si la página pasó por Azure): entran las que la rejilla no tiene.
            page_layout = engine.cached(page) if isinstance(engine, ocr.AzureLayout) else None
            if page_layout and page_layout.tables:
                extra = T.add_layout_tables(tables, page_layout.tables, words)
                for t in extra:
                    T.finish_table(t, R.title_above(t.bbox, span_dicts))
                tables.extend(extra)
                if extra:
                    res.notes.append(f"p{pno}: {len(extra)} tablas del modelo de maquetación de Azure")

            # ---- regiones
            regions = R.detect_regions(rect, span_dicts, tables, rasters, drawings, img, scale)
            region_ids = [f"{page_id}_g{i:03d}" for i in range(len(regions))]
            table_ids = [f"{page_id}_t{i:02d}" for i in range(len(tables))]
            table_region = {r.table_idx: region_ids[i] for i, r in enumerate(regions) if r.table_idx is not None}
            for i, r in enumerate(regions):
                res.regions.append({
                    "region_id": region_ids[i], "page_id": page_id, "doc_id": doc_id, "tag": tag, "rev": rev,
                    "region_type": r.region_type, "title_text": r.title_text, "bbox_pt": bbox_struct(r.bbox),
                    "rotation": r.rotation, "is_raster": r.is_raster, "is_empty_or_hold": r.is_empty_or_hold,
                    "table_id": table_ids[r.table_idx] if r.table_idx is not None else None,
                    "detection_method": "RULES", "confidence": r.confidence})
            table_methods = [t.source or _table_method(t, words, word_span, visible) for t in tables]
            for i, t in enumerate(tables):
                res.tables.append({
                    "table_id": table_ids[i], "page_id": page_id, "doc_id": doc_id, "tag": tag, "rev": rev,
                    "bbox_pt": bbox_struct(t.bbox), "region_id": table_region.get(i), "rotation": t.rotation,
                    "header_levels": t.header_levels, "n_rows": len(t.cells), "n_cols": len(t.cells[0]) if t.cells else 0,
                    "header": t.header, "column_roles": t.column_roles, "cells": t.cells, "table_kind_guess": t.kind,
                    "method": table_methods[i], "detection_confidence": t.confidence})

            # ---- fragmentos: los que cruzan celdas de una tabla se parten, uno por celda
            # Hay tablas detectadas que se solapan (formularios API 650: un bloque grande con tablas dentro) y una
            # palabra puede estar en dos. El fragmento se parte por la celda de la última tabla, como siempre;
            # para table_cells cuentan todas las celdas que contienen alguna de sus palabras.
            cell_of_word: dict[int, tuple] = {}
            cells_of_word: dict[int, list[tuple]] = {}
            for ti, t in enumerate(tables):
                # Una rejilla de un plano que no se ha sabido leer (sin tipo ni papel de columna) se guarda, pero no
                # parte el texto: puede ser geometría del dibujo, y la línea original se perdería.
                splits = not (is_drawing and t.kind == "UNKNOWN" and all(r == "UNKNOWN" for r in t.column_roles))
                for k, (r, c) in t.word_cells.items():
                    if splits:
                        cell_of_word[k] = (ti, r, c)
                    cells_of_word.setdefault(k, []).append((ti, r, c))
            words_of_span: dict[int, list[int]] = {}
            for k, si in enumerate(word_span):
                words_of_span.setdefault(si, []).append(k)
            pieces = []   # (RawSpan, texto, bbox, visible, palabras del fragmento)
            vis_index = {id(s): i for i, s in enumerate(visible)}
            originals = {}
            for original_idx, (s, v) in enumerate(zip(spans_all, vis_all)):
                # La línea completa no es otra fila de evidencia: se repite como contexto de sus trozos.
                # line_id permite reunirlos sin confundir dos líneas iguales en posiciones distintas.
                readable = fuentes.is_symbol_span(s) or fuentes.is_legible(s)
                originals[id(s)] = {
                    "line_id": f"{page_id}_l{original_idx:05d}",
                    "text_raw": (s.raw if s.raw is not None else s.text) if s.source == "PDF_TEXT" else None,
                    "text": s.text if readable else None,
                    "bbox_pt": bbox_struct(s.bbox),
                }
                si = vis_index.get(id(s)) if v else None
                ks = words_of_span.get(si, []) if si is not None else []
                groups: dict = {}
                for k in ks:
                    groups.setdefault(cell_of_word.get(k), []).append(k)
                if len(groups) > 1:
                    for key, gk in groups.items():
                        pieces.append((s, " ".join(words[k]["text"] for k in gk),
                                       R._union([words[k]["bbox"] for k in gk]), True, gk))
                else:
                    pieces.append((s, s.text, s.bbox, v, ks))
            cell_spans: dict[tuple, list[tuple[str, P.RawSpan]]] = {}   # celda → (span_id, fragmento)
            for idx, (s, text, b, v, wk) in enumerate(pieces):
                span_id = f"{page_id}_s{idx:05d}"
                for cell in {c for k in wk for c in cells_of_word.get(k, ())}:
                    cell_spans.setdefault(cell, []).append((span_id, s))
                symbol = fuentes.is_symbol_span(s)
                clean = text if (symbol or fuentes.is_legible(s)) else None
                kind = "SYMBOL" if symbol else (token_kind(clean) if clean else None)
                num, unit = numeric_and_unit(clean, kind, nf) if clean and not symbol else (None, None)
                ri = R.region_of(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), regions)
                from_pdf = s.source == "PDF_TEXT"
                res.spans.append({
                    "span_id": span_id, "page_id": page_id, "doc_id": doc_id, "tag": tag, "rev": rev,
                    "region_id": region_ids[ri] if ri is not None else None,
                    "text_raw": (s.raw if s.raw is not None else text) if from_pdf else None,
                    "text": clean, "decode_method": s.decode,
                    "original_span": originals[id(s)],
                    "bbox_pt": bbox_struct(b), "angle_deg": float(s.angle),
                    "font_size": effective_size(s) if from_pdf else None,
                    "source": s.source, "ocr_confidence": s.conf, "is_visible": bool(v),
                    "token_kind": kind, "numeric_value": num, "unit_hint": unit})

            # ---- celdas: una fila por celda de cada tabla, también las vacías, enlazada a sus fragmentos
            for ti, t in enumerate(tables):
                for c in T.cell_rows(t, nf):
                    got = cell_spans.get((ti, c["row_idx"], c["col_idx"]), [])
                    res.cells.append({
                        "cell_id": f"{table_ids[ti]}_r{c['row_idx']:02d}_c{c['col_idx']:02d}",
                        "table_id": table_ids[ti], "page_id": page_id, "doc_id": doc_id, "tag": tag, "rev": rev,
                        **c, "bbox_pt": bbox_struct(c["bbox_pt"]), "span_ids": [sid for sid, _ in got],
                        "method": t.source or (_text_method([s for _, s in got]) if got else table_methods[ti])})

            # ---- imágenes: vista general y recortes
            ov_local = out_dir / "derived" / doc_id / f"p{pno:03d}_overview.png"
            ow, oh, _ = P.render_overview(page, ov_local)
            ov_remote = f"{derived_root}/{doc_id}/p{pno:03d}_overview.png"
            res.images.append((str(ov_local), ov_remote))
            if with_tiles:
                for r_, c_, tb in P.tile_grid(rect.width, rect.height):
                    t_local = out_dir / "derived" / doc_id / "tiles" / f"p{pno:03d}_r{r_:02d}c{c_:02d}.png"
                    pw, ph, tink = P.render_tile(page, tb, t_local)
                    t_remote = f"{derived_root}/{doc_id}/tiles/p{pno:03d}_r{r_:02d}c{c_:02d}.png"
                    res.images.append((str(t_local), t_remote))
                    res.tiles.append({
                        "tile_id": f"{page_id}_r{r_:02d}c{c_:02d}", "page_id": page_id, "doc_id": doc_id, "tag": tag,
                        "rev": rev, "grid_row": r_, "grid_col": c_, "bbox_pt": bbox_struct(tb),
                        "overlap_pt": config.TILE_OVERLAP_PT, "dpi": config.TILE_DPI, "px_w": pw, "px_h": ph,
                        "image_path": t_remote, "ink_ratio": round(tink, 5)})

            # ---- página
            table_area = sum(R._area(t.bbox) for t in tables) / area
            ptype, pconf = P.page_type(hint, " ".join(legible_texts).upper(), n_words, quality, table_area,
                                       ink, raster_cov, n_pages, P.square_boxes(drawings))
            pdf_visible = [s for s in visible if s.source == "PDF_TEXT"]
            res.pages.append({
                "page_id": page_id, "doc_id": doc_id, "tag": tag, "rev": rev, "page_no": pno, "preproc_version": ver,
                "width_pt": round(rect.width, 2), "height_pt": round(rect.height, 2),
                "paper_size": P.paper_size(rect.width, rect.height), "rotation": declared[page.number],
                "content_rotation": P.content_rotation(visible), "text_quality": quality, "route": route,
                "n_text_chars": n_chars, "garbled_ratio": round(garb, 4), "n_vector_paths": len(drawings),
                "raster_coverage": round(raster_cov, 4), "median_font_pt": P.median([effective_size(s) for s in pdf_visible]),
                "page_type": ptype, "page_type_confidence": pconf,
                "printed_page_label": P.printed_label(legible_texts),
                "overview_path": ov_remote, "overview_px_w": ow, "overview_px_h": oh,
                "raster_dpi": config.TILE_DPI, "processed_at": now})
            n_ocr = len(ocr_spans)
            n_fixed = sum(1 for s in visible if s.decode != "NONE" and s.source == "PDF_TEXT")
            if n_ocr or n_fixed:
                res.notes.append(f"p{pno}: {quality} → {route}: {n_fixed} fragmentos reparados, {n_ocr} líneas de OCR")
    alert = data_alert(page_routes)
    if alert["data_alert"]:
        res.notes.insert(0, "⚠ ALERTA · " + alert["data_alert_detail"])
    res.doc_update = {
        "doc_id": doc_id, "page_count": n_pages, "text_quality": worst,
        "number_format": nf, "languages": languages_of(all_legible_text) or None,
        "ingest_status": "PREPROCESSED", "ingest_error": None, **alert}


def _table_method(t: T.Table, words: list[dict], word_span: list[int], visible: list[P.RawSpan]) -> str:
    """De dónde sale el texto de las celdas de la tabla: ver _text_method."""
    return _text_method([visible[word_span[k]] for k in t.word_cells])


def _text_method(spans: list[P.RawSpan]) -> str:
    """De dónde sale un texto: OCR_TESSERACT o AZURE_DI si algún fragmento viene del OCR de la página,
    FONT_MAP_FIX si viene de texto reparado (ruta B), PDF_TEXT si todo es capa de texto buena."""
    for src in ("CLAUDE_VISION", "AZURE_DI", "OCR_TESSERACT"):
        if any(s.source == src for s in spans):
            return src
    if any(s.decode != "NONE" for s in spans):
        return "FONT_MAP_FIX"
    return "PDF_TEXT"

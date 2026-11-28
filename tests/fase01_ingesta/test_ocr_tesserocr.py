"""Tesseract sin ejecutable: la librería tesserocr con VELLUM_TESSDATA (para entornos sin apt).

Los .traineddata no van en el repo: se usan los de VELLUM_TESSDATA o los del Tesseract del sistema."""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from vellum.fase01_ingesta.preprocesado import ocr

TESSDATA = next((Path(d) for d in (os.environ.get("VELLUM_TESSDATA"), "/usr/share/tesseract-ocr/5/tessdata",
                                   "/usr/share/tesseract-ocr/4.00/tessdata") if d and Path(d).is_dir()), None)


@pytest.fixture(autouse=True)
def _limpia_caches():
    ocr._cli_langs.cache_clear()
    ocr._lib_langs.cache_clear()
    yield
    ocr._cli_langs.cache_clear()
    ocr._lib_langs.cache_clear()


def test_parse_tsv_reparte_palabras_por_imagen():
    tsv = "\n".join([
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
        "5\t1\t1\t1\t1\t1\t10\t20\t30\t40\t91.5\tN1",
        "4\t1\t1\t1\t1\t0\t10\t20\t30\t40\t-1\t",          # nivel de línea: se ignora
        "5\t2\t1\t1\t1\t1\t1\t2\t3\t4\t-1\tX",             # confianza -1 → 0
        "5\t9\t1\t1\t1\t1\t1\t2\t3\t4\t50\tfuera",         # página que no existe
    ])
    out = ocr.parse_tsv(tsv, 2)
    assert [w["text"] for w in out[0]] == ["N1"]
    assert out[0][0]["box"] == (10, 20, 40, 60) and out[0][0]["conf"] == pytest.approx(0.915)
    assert out[1][0]["conf"] == 0.0


def test_tessdata_trae_ingles_y_espanol():
    if TESSDATA is None:
        pytest.skip("sin carpeta de .traineddata (VELLUM_TESSDATA o la del sistema)")
    assert {p.stem for p in TESSDATA.glob("*.traineddata")} >= {"eng", "spa"}


def test_sin_ejecutable_ni_tessdata_no_hay_motor(monkeypatch):
    monkeypatch.setenv("VELLUM_TESSERACT", "tesserocr")
    monkeypatch.delenv("VELLUM_TESSDATA", raising=False)
    assert ocr.tesseract_langs() is None
    assert ocr.make_engine("auto") is None or isinstance(ocr.make_engine("auto"), ocr.AzureLayout)


def test_tesserocr_lee_una_palabra(monkeypatch, tmp_path):
    pytest.importorskip("tesserocr")
    if TESSDATA is None:
        pytest.skip("sin carpeta de .traineddata")
    monkeypatch.setenv("VELLUM_TESSERACT", "tesserocr")
    monkeypatch.setenv("VELLUM_TESSDATA", str(TESSDATA))
    eng = ocr.Tesseract(threads=1)
    assert eng.backend == "tesserocr" and eng.langs == "eng+spa"
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=200, height=60)
    page.insert_text((10, 40), "NOZZLE", fontsize=28)
    pix = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    (text, conf), = eng.read_crops([img])
    assert "NOZZLE" in text.upper() and conf > 0.5

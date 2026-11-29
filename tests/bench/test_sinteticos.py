"""Banco de planos sintéticos: los modelos limpios lo son, el PDF es vectorial y determinista, y la verdad cumple el
contrato y cuadra con el plano."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

pymupdf = pytest.importorskip("pymupdf")

from bench.sinteticos.lienzo import hoja as H  # noqa: E402

if not all(Path(p).exists() for p in H._FUENTES_SISTEMA.values()):
    pytest.skip("faltan las fuentes (fonts-urw-base35, fonts-dejavu-core)", allow_module_level=True)

from bench.sinteticos import verdad  # noqa: E402
from bench.sinteticos.comprobar import problemas  # noqa: E402
from bench.sinteticos.equipos import c1101, catalogo  # noqa: E402
from bench.sinteticos.plantillas import columna  # noqa: E402


def test_modelos_limpios_sin_problemas():
    for tag, revisiones, _, _ in catalogo(trampas=False):
        for e in revisiones:
            assert problemas(e) == [], f"{tag} rev {e.rev}"


def test_revision_2_cambia_lo_declarado():
    r1 = c1101.construir()
    r2 = c1101.revision_2(r1)
    assert r1.boquilla("N1").nps == 10 and r2.boquilla("N1").nps == 12
    assert r1.boquilla("N7").orient == 315 and r2.boquilla("N7").orient == 330
    assert {b.marca for b in r2.boquillas} - {b.marca for b in r1.boquillas} == {"A2"}
    assert r2.mawp() != r1.mawp() and r2.p_prueba() != r1.p_prueba()


def _pdf(e) -> bytes:
    doc, _ = columna.dibujar(e)
    doc.set_metadata({"creationDate": "D:20261002000000Z", "modDate": "D:20261002000000Z", "producer": "PyMuPDF"})
    return doc.tobytes(garbage=4, deflate=True, no_new_id=True)


def test_pdf_vectorial_con_texto_real_y_determinista():
    e = c1101.construir()
    a, b = _pdf(e), _pdf(e)
    assert hashlib.sha256(a).hexdigest() == hashlib.sha256(b).hexdigest()
    pg = pymupdf.open(stream=a, filetype="pdf")[0]
    texto = pg.get_text()
    assert len(pg.get_fonts()) >= 3
    assert len(pg.get_text("words")) > 1500
    assert "­" not in texto and "�" not in texto  # sin guiones blandos ni glifos perdidos
    for s in ("+23765 TO T.L.", "-1450 TO T.L.", "27300 T.L. TO T.L.", "1500 TO ℄", "B.C.D. = Ø 3300",
              "L1-3-5", "INTERNAL DESIGN PRESSURE"):
        assert s in texto, s
    assert not pg.get_images(), "sin raster"


def test_verdad_cumple_el_contrato_y_cuadra_con_el_plano(tmp_path):
    e = c1101.construir()
    doc, h = columna.dibujar(e)
    m = verdad.escribir(tmp_path, e, 1, "GAD_SYN-C-1101_rev1.pdf", h.palabras)
    assert len(m.nozzles) == len(e.boquillas) == 33
    assert sum(s.length.value for s in m.shell.sections) == m.shell.tangent_length.value == 27300
    n1 = m.nozzle("N1")
    assert n1.size.value == 10 and n1.elevation.value == 23765
    assert n1.size.source.text == '10"' and n1.elevation.source.text == "+23765 TO T.L."
    # la caja de la fuente contiene ese texto en el PDF
    pg = pymupdf.open(stream=doc.tobytes(), filetype="pdf")[0]
    caja = pymupdf.Rect(*[getattr(n1.elevation.source.boxes[0], k) for k in ("x0", "y0", "x1", "y1")])
    assert "+23765" in pg.get_textbox(caja + (-1, -1, 1, 1))
    t = json.loads((tmp_path / "verdad" / "SYN-C-1101_rev1.json").read_text(encoding="utf-8"))
    assert {b["marca"] for b in t["boquillas"]} == {b.marca for b in e.boquillas}
    assert t["geometria"]["longitud_tl_tl"] == 27300

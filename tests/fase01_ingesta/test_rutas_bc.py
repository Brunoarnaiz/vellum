"""Tests sin conexión de las rutas B (reparar texto ilegible) y C (OCR)."""

import numpy as np

from vellum.fase01_ingesta.preprocesado import fuentes as fontfix
from vellum.fase01_ingesta.preprocesado import ocr
from vellum.fase01_ingesta.preprocesado.paginas import RawSpan, even_chars


def span(codes: str, font: str = "Calibri", x0: float = 0.0, angle: float = 0.0) -> RawSpan:
    chars = [(c, (x0 + i * 5, 0, x0 + i * 5 + 5, 10)) for i, c in enumerate(codes)]
    return RawSpan(codes, (x0, 0, x0 + 5 * len(codes), 10), angle, 10.0, 0, False, chars, [font] * len(codes))


# ---------------------------------------------------------------- ruta B

def test_fuentes_de_simbolos_no_son_texto_ilegible():
    s = span("", font="Wingdings3")
    assert fontfix.is_symbol_font("Wingdings2") and fontfix.is_symbol_font("SegoeUISymbol")
    assert fontfix.is_symbol_span(s) and fontfix.is_legible(s)
    assert fontfix.quality_text(s) == ""


def test_fuente_rota_detectada_por_palabras():
    rotos = [span("&KE\x18K^", x0=i * 100) for i in range(4)]
    buenos = [span("SHELL", font="Arial", x0=500 + i * 100) for i in range(4)]
    assert fontfix.broken_fonts([rotos + buenos]) == {"Calibri"}


def test_tramos_cortan_por_fuente_y_tratan_el_espacio_de_mupdf_como_codigo():
    s = span("ϭ͘ Ͳ")                       # «1.-» con el espacio que MuPDF mete tras el punto
    (u,) = fontfix.units_of(s, {"Calibri"}, 0)
    assert u.codes == ["ϭ", "͘", " ", "Ͳ"] and u.rotate == 0
    mixto = RawSpan("ab cd", (0, 0, 25, 10), 0.0, 10, 0, False,
                    [(c, (i * 5, 0, i * 5 + 5, 10)) for i, c in enumerate("ab cd")],
                    ["Calibri", "Calibri", None, "Arial", "Arial"])
    (u2,) = fontfix.units_of(mixto, {"Calibri"}, 0)
    assert u2.codes == ["a", "b"]


def test_votacion_aprende_la_tabla_y_corrige_lecturas_sueltas():
    # FONDOS = & K E \x18 K ^ ; SHELL = ^ , \x1c > >  (códigos de la Calibri rota del dataset)
    units, reads = [], []
    for i in range(6):
        units.append(fontfix.Unit(0, "Calibri", list("&KE\x18K^"), (0, 0, 1, 1), 0))
        reads.append(("FONDOS" if i != 2 else "F0NDOS", 0.95))     # una lectura mala: 0 por O
    for _ in range(4):
        units.append(fontfix.Unit(0, "Calibri", list("^,\x1c>>"), (0, 0, 1, 1), 0))
        reads.append(("|SHELL", 0.9))                                # borde de celda leído como |
    units.append(fontfix.Unit(0, "Calibri", list("ϭ͘ Ͳ"), (0, 0, 1, 1), 0))
    reads.append(("1.-", 0.9))
    m = fontfix.decide(*fontfix.vote(units, reads))["Calibri"]
    assert "".join(m[c][0] for c in "&KE\x18K^") == "FONDOS"
    assert "".join(m[c][0] for c in "^,\x1c>>") == "SHELL"
    assert " " not in m                                              # el espacio de MuPDF no es letra


def test_aplicar_traduce_descarta_el_espacio_de_mupdf_y_marca_lo_desconocido():
    fix = fontfix.FontFix({"Calibri"}, {"Calibri": {"ϭ": ("1", 0.99), "ϲ": ("6", 0.98), "͕": (",", 0.9)}})
    out = fix.apply(span("ϭϲ͕ ϲ"))
    assert out.text == "16,6" and out.decode == "FONT_MAP_FIX" and out.conf == 0.9
    assert out.raw == "ϭϲ͕ ϲ"
    raro = fix.apply(span("ϭ\x7f"))
    assert raro.text == "1�" and raro.conf == 0.0
    sin_tocar = span("HOLA", font="Arial")
    assert fix.apply(sin_tocar) is sin_tocar


def test_fragmento_sin_traducir_usa_la_lectura_de_su_recorte():
    s = span("\x01\x02\x03\x04")
    fix = fontfix.FontFix({"Calibri"}, {"Calibri": {}}, span_reads={id(s): ("Rev.", 0.9)})
    out = fix.apply(s)
    assert out.text == "Rev." and out.decode == "OCR" and out.source == "PDF_TEXT" and fontfix.is_legible(out)


def test_normal_y_negrita_suman_votos_si_sus_tablas_coinciden():
    w, c = {}, {}
    from collections import Counter
    for font, n in (("Calibri", 10), ("Calibri,Bold", 3)):
        for code, ch in zip("abcdef", "ABCDEF"):
            w[(font, code)] = Counter({ch: float(n)})
            c[(font, code)] = Counter({ch: n})
    w[("Calibri", "Y")] = Counter({"Q": 5.0})
    c[("Calibri", "Y")] = Counter({"Q": 5})
    maps = fontfix.decide(w, c)
    assert maps["Calibri,Bold"]["Y"][0] == "Q"                    # la negrita aprovecha la Q de la normal
    assert fontfix.family_of("Calibri,Bold") == fontfix.family_of("Calibri") == "Calibri"


# ---------------------------------------------------------------- ruta C

def test_cajas_al_deshacer_el_giro_de_la_imagen():
    h, w = 40, 100
    img = np.zeros((h, w))
    img[5:9, 60:70] = 1                                            # bloque en x 60-70, y 5-9
    for rot, k in ((90, -1), (270, 1)):
        r = np.rot90(img, k)
        ys, xs = np.nonzero(r)
        box = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)
        assert tuple(round(v) for v in ocr.unrotate_box(box, rot, h, w)) == (60, 5, 70, 9)
    assert ocr.text_angle_for(90) == 90.0 and ocr.text_angle_for(270) == 270.0


def test_filtro_de_basura_del_ocr():
    assert not ocr.plausible_word("|||", 0.99)
    assert not ocr.plausible_word("—", 0.99)
    assert not ocr.plausible_word("l", 0.95)
    assert ocr.plausible_word("N9", 0.8) and ocr.plausible_word("EL.+12500", 0.8)
    assert not ocr.plausible_word("N9", 0.5)
    sola = lambda t, c: ocr.OcrLine(t, (0, 0, 1, 1), 0.0, c, [(t, (0, 0, 1, 1), c)])
    assert ocr.isolated_junk(sola("NN", 0.88)) and ocr.isolated_junk(sola("ow", 0.92))
    assert not ocr.isolated_junk(sola("RF", 0.96)) and not ocr.isolated_junk(sola("N13", 0.75))


def test_deduplicado_y_quitar_lo_que_ya_tiene_la_capa_de_texto():
    a = (0.9 * 4, "SHELL", (0, 0, 50, 10), 0.0, 0.9, (0, 1, 1, 1), 1)
    b = (0.6 * 4, "SHFLL", (1, 0, 51, 10), 0.0, 0.6, (1, 1, 1, 1), 1)   # la misma palabra en otro recorte
    c = (0.9 * 2, "N2", (58, 0, 75, 10), 0.0, 0.9, (0, 1, 1, 1), 2)
    kept = ocr.dedupe([a, b, c])
    assert {k[1] for k in kept} == {"SHELL", "N2"}
    lines = ocr.group_lines(kept)
    assert len(lines) == 1 and lines[0].text == "SHELL N2"      # mismo renglón, hueco pequeño
    rest = ocr.subtract(lines, covered=[(0, 0, 50, 10)])
    assert [ln.text for ln in rest] == ["N2"]


def test_rejilla_del_ocr_cubre_la_pagina_con_solape():
    grid = ocr.ocr_grid(2384, 1684, 576, 96)
    assert min(g[0] for g in grid) == 0 and abs(max(g[2] for g in grid) - 2384) < 1e-6
    assert abs(max(g[3] for g in grid) - 1684) < 1e-6
    assert all(abs((g[2] - g[0]) - 576) < 1e-6 for g in grid)


def test_document_intelligence_a_puntos():
    pg = {"width": 8.5, "height": 11, "unit": "inch",
          "words": [{"content": "N1", "polygon": [1, 1, 1.5, 1, 1.5, 1.2, 1, 1.2], "confidence": 0.99,
                     "span": {"offset": 0, "length": 2}},
                    {"content": "6\"", "polygon": [1.6, 1, 1.9, 1, 1.9, 1.2, 1.6, 1.2], "confidence": 0.9,
                     "span": {"offset": 3, "length": 2}}],
          "lines": [{"content": "N1 6\"", "polygon": [1, 1, 1.9, 1, 1.9, 1.2, 1, 1.2],
                     "spans": [{"offset": 0, "length": 5}]}]}
    (ln,) = ocr.lines_from_di(pg, 612, 792)
    assert ln.text == 'N1 6"' and ln.angle == 0.0 and abs(ln.conf - 0.945) < 1e-9
    assert tuple(round(v, 1) for v in ln.bbox) == (72.0, 72.0, 136.8, 86.4)
    assert len(ln.words) == 2


def test_cajas_aproximadas_por_letra():
    cs = even_chars("ABCD", (0, 0, 40, 10), 0.0)
    assert cs[0] == ("A", (0.0, 0, 10.0, 10)) and cs[-1][1][2] == 40
    vert = even_chars("AB", (0, 0, 10, 40), 90.0)                 # de abajo arriba: la A abajo
    assert vert[0][1][3] == 40 and vert[1][1][1] == 0


# ---------------------------------------------------------------- alerta de datos no garantizados

def test_alerta_del_documento_si_alguna_pagina_no_entra_por_la_ruta_a():
    from vellum.fase01_ingesta.preprocesado.documento import _page_ranges, data_alert
    assert _page_ranges([10, 9, 1, 2, 3, 7]) == "p1-3, p7, p9-10"
    ok = data_alert([(1, "PDF_TEXT"), (2, "PDF_TEXT")])
    assert ok == {"data_alert": False, "data_alert_pages": None, "data_alert_detail": None}
    a = data_alert([(1, "PDF_TEXT"), (7, "MIXED"), (9, "OCR"), (10, "OCR"), (11, "FONT_MAP_FIX")])
    assert a["data_alert"] is True and a["data_alert_pages"] == [7, 9, 10, 11]
    assert a["data_alert_detail"].startswith("Datos no garantizados: p11 texto reparado de fuentes rotas (ruta B) · "
                                             "p9-10 texto leído por OCR (ruta C) · p7 parte del texto leído por OCR")


# ---------------------------------------------------------------- signos de ancho cero (ruta B)

def _span(chars, fonts, size=4.0):
    return RawSpan("".join(c for c, _ in chars), (0, 0, 20, 5), 0.0, size, 0, False, chars, fonts)


def test_el_espacio_falso_tras_un_signo_de_ancho_cero_se_absorbe():
    """«8.4» llega como 8 · punto de ancho cero · «espacio» donde está dibujado el punto · 4."""
    broken = {"Calibri"}
    for space_font in (None, "Calibri"):          # MuPDF lo mete sin fuente o con la fuente rota
        s = _span([("a", (0, 0, 2, 5)), ("p", (2, 0, 2, 5)), (" ", (2, 0, 3, 5)), ("b", (3, 0, 5, 5))],
                  ["Calibri", "Calibri", space_font, "Calibri"])
        out = fontfix.absorb_zero_width(s, broken)
        assert [c for c, _ in out.chars] == ["a", "p", "b"] and out.chars[1][1] == (2, 0, 3, 5)
        (u,) = fontfix.units_of(s, broken, 0)
        assert u.codes == ["a", "p", "b"]          # un solo tramo: el signo entra en el recorte y el número no se parte
    # Un espacio de verdad tras el signo deja un hueco mayor y se conserva
    real = _span([("a", (0, 0, 2, 5)), ("p", (2, 0, 2, 5)), (" ", (2, 0, 4.2, 5)), ("b", (4.2, 0, 6, 5))],
                 ["Calibri", "Calibri", None, "Calibri"])
    assert fontfix.absorb_zero_width(real, broken) is real
    # Tras una letra con anchura normal, el espacio no se toca
    word = _span([("a", (0, 0, 2, 5)), (" ", (2, 0, 3, 5)), ("b", (3, 0, 5, 5))], ["Calibri", None, "Calibri"])
    assert fontfix.absorb_zero_width(word, broken) is word


def test_letras_desconocidas_se_rellenan_con_la_lectura_solo_si_todo_lo_demas_coincide():
    chars = [("N", 1), (fontfix.UNKNOWN, 2), ("A", 3)]
    assert fontfix.patch_unknown(chars, ("N/A", 0.95)) == ([("N", 1), ("/", 2), ("A", 3)], 0.95)
    assert fontfix.patch_unknown(chars, ("N/A", 0.6)) is None           # lectura poco segura
    assert fontfix.patch_unknown(chars, ("M/A", 0.95)) is None          # no coincide en lo que ya se sabía
    assert fontfix.patch_unknown(chars, ("N/AB", 0.95)) is None         # no tiene las mismas letras
    assert fontfix.patch_unknown([(fontfix.UNKNOWN, 1)], ("X", 0.99)) is None   # nada conocido con que contrastar


# ---------------------------------------------------------------- modelo de maquetación de Azure

class _Resp:
    def __init__(self, status, body=None, headers=None, text=""):
        self.status_code, self._body, self.headers, self.text = status, body, headers or {}, text

    def json(self):
        return self._body


class _FakeAzure:
    """Sesión HTTP falsa: guarda las peticiones y devuelve las respuestas preparadas, en orden."""
    def __init__(self, posts, result):
        self.posts, self.result, self.sent, self.polls = list(posts), result, [], 0

    def post(self, url, data=None, timeout=None, headers=None):
        self.sent.append((url, headers.get("Content-Type"), data[:8]))
        return self.posts.pop(0)

    def get(self, url, headers=None, timeout=None):
        self.polls += 1
        return _Resp(200, {"status": "succeeded", "analyzeResult": self.result})


def _di_result():
    """Página de 1000 × 500 px con dos palabras horizontales, una cota vertical y una tabla de 2 × 2."""
    def word(text, x0, y0, x1, y1, conf, off):
        return {"content": text, "polygon": [x0, y0, x1, y0, x1, y1, x0, y1], "confidence": conf,
                "span": {"offset": off, "length": len(text)}}

    def cell(r, c, text, x0, y0, x1, y1, kind=None):
        out = {"rowIndex": r, "columnIndex": c, "content": text,
               "boundingRegions": [{"pageNumber": 1, "polygon": [x0, y0, x1, y0, x1, y1, x0, y1]}]}
        return dict(out, kind=kind) if kind else out

    vertical = {"content": "3200", "polygon": [900, 400, 900, 300, 920, 300, 920, 400], "confidence": 0.97,
                "span": {"offset": 20, "length": 4}}
    return {"pages": [{"width": 1000, "height": 500, "unit": "pixel",
                       "words": [word("N1", 100, 100, 140, 120, 0.99, 0), word("150#", 200, 100, 280, 120, 0.98, 3),
                                 word("R.F.", 300, 100, 360, 120, 0.96, 8), word("|", 400, 100, 404, 120, 0.9, 13),
                                 word("zz", 500, 100, 540, 120, 0.2, 15), vertical],
                       "lines": [{"content": "N1 150# R.F. | zz", "polygon": [100, 100, 540, 100, 540, 120, 100, 120],
                                  "spans": [{"offset": 0, "length": 17}]},
                                 {"content": "3200", "polygon": vertical["polygon"], "spans": [{"offset": 20, "length": 4}]}]}],
            "tables": [{"rowCount": 2, "columnCount": 2,
                        "cells": [cell(0, 0, "MARK", 90, 60, 190, 90, "columnHeader"), cell(0, 1, "RATING", 190, 60, 290, 90, "columnHeader"),
                                  cell(1, 0, "N1", 90, 90, 190, 130), cell(1, 1, "150#", 190, 90, 290, 130)]}]}


def test_maquetacion_de_azure_lineas_tablas_y_reintentos():
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page(width=2000, height=1000)       # más de 17 pulgadas: como PDF no cabría
    fake = _FakeAzure([_Resp(429), _Resp(400, text="Invalid feature ocrHighResolution"),
                       _Resp(202, headers={"Operation-Location": "https://x/op"})], _di_result())
    eng = ocr.AzureLayout("https://x/", "clave", session=fake)
    import vellum.fase01_ingesta.preprocesado.ocr as O
    real_sleep, O.time.sleep = O.time.sleep, lambda _: None
    try:
        lay = eng.layout(page)
        assert eng.layout(page) is lay and eng.calls == 1            # una llamada por página: el resultado se guarda
    finally:
        O.time.sleep = real_sleep
    # Siempre imagen (nunca PDF) y con reintento sin el extra que el recurso no admite
    assert all(ct == "image/png" and head == b"\x89PNG\r\n\x1a\n" for _, ct, head in fake.sent)
    assert "features=ocrHighResolution" in fake.sent[0][0] and "features" not in fake.sent[-1][0]
    assert "prebuilt-layout:analyze" in fake.sent[0][0] and lay.sent_as == "png a 300 ppp"
    # Las palabras cortas de tabla (R.F.) se conservan; el borde de celda y la palabra sin confianza, no
    assert [ln.text for ln in lay.lines] == ["N1 150# R.F.", "3200"] and lay.words_dropped == 2
    assert lay.lines[1].angle == 90.0                                 # cota de abajo arriba
    assert tuple(round(v) for v in lay.lines[0].words[0][1]) == (200, 200, 280, 240)   # 1000 px → 2000 pt
    (t,) = lay.tables
    assert (t.n_rows, t.n_cols) == (2, 2) and tuple(round(v) for v in t.bbox) == (180, 120, 580, 260)
    # Ruta B: lectura de un tramo por su caja, en el orden en que se lee
    words = [w for ln in lay.lines for w in ln.words]
    assert ocr.unit_read((395, 195, 725, 245), 0, words) == ("150# R.F.", (0.98 + 0.96) / 2)
    assert ocr.unit_read((0, 0, 10, 10), 0, words) == ("", 0.0)


def test_tabla_de_azure_a_celdas_y_convivencia_con_la_rejilla():
    from vellum.fase01_ingesta import tablas as T
    lay = ocr.layout_from_di(_di_result(), 1000, 500)
    words = [{"text": w[0], "bbox": w[1], "angle": ln.angle} for ln in lay.lines for w in ln.words]
    t = T.table_from_layout(lay.tables[0], words)
    assert t.source == "AZURE_DI" and t.cells == [["MARK", "RATING"], ["N1", "150#"]] and t.header_levels == 1
    assert t.column_roles[0] == "MARK" and t.word_cells == {0: (1, 0), 1: (1, 1)}
    rows = T.cell_rows(t, "DECIMAL_POINT")
    assert [r["text"] for r in rows] == ["MARK", "RATING", "N1", "150#"]
    assert rows[3]["bbox_pt"] == (190.0, 90.0, 290.0, 130.0) and rows[3]["row_key"] == "N1" and rows[0]["is_header"]
    # Una rejilla ya identificada en el mismo sitio manda; una sin identificar deja entrar la de Azure
    grid = T.Table(bbox=(80, 50, 300, 140), cells=[["a"]], header_levels=0, header=[""], column_roles=["UNKNOWN"],
                   kind="NOZZLE_SCHEDULE", rotation=0, confidence=0.9)
    assert T.add_layout_tables([grid], lay.tables, words) == []
    grid.kind = "UNKNOWN"
    assert len(T.add_layout_tables([grid], lay.tables, words)) == 1


def test_la_ruta_b_vota_con_las_lecturas_de_azure_y_cae_a_tesseract_si_falla():
    import pymupdf

    class Reader:
        source = "AZURE_DI"

        def __init__(self, fail=False):
            self.fail, self.asked = fail, 0

        def read_units(self, doc, units):
            self.asked += 1
            if self.fail:
                raise RuntimeError("401")
            return [("".join({"a": "N", "b": "1", "c": "2"}[c] for c in u.codes), 0.99) for u in units]

    def spans():
        box = lambda i: (10 + 6 * i, 10, 16 + 6 * i, 20)
        return [[_span([(c, box(i)) for i, c in enumerate(text)], ["Rota"] * len(text), 10.0)
                 for text in ("ab", "ac", "abc", "acb", "aab", "abb", "acc", "aba")]]

    doc = pymupdf.open()
    doc.new_page()
    old = fontfix.broken_fonts
    fontfix.broken_fonts = lambda _: {"Rota"}
    try:
        fix = fontfix.learn(doc, spans(), Reader())
        assert fix.reader == "AZURE_DI" and {c: v[0] for c, v in fix.maps["Rota"].items()} == {"a": "N", "b": "1", "c": "2"}
        assert fix.apply(spans()[0][2]).text == "N12"
        failing = Reader(fail=True)
        fix = fontfix.learn(doc, spans(), failing)
        assert failing.asked == 1 and any("Azure falló" in n for n in fix.notes)
        assert fix.reader in ("OCR_TESSERACT", None)         # con Tesseract instalado lee él; si no, sin tabla
    finally:
        fontfix.broken_fonts = old

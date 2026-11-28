"""Lectura de tablas con visión (vision.py) y su paso por el preprocesado, sin llamar a ningún modelo."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

import pymupdf
import pytest

from vellum.fase01_ingesta import config
from vellum.fase01_ingesta import tablas as T
from vellum.fase01_ingesta.preprocesado import documento as preprocess
from vellum.fase01_ingesta.preprocesado import paginas as P
from vellum.fase01_ingesta.preprocesado import vision
from vellum.fase01_ingesta.tablas import Seg


# ---------------------------------------------------------------- ayudas

def H(y, a, b):
    return Seg(y, a, b)


def V(x, a, b):
    return Seg(x, a, b)


def counts(rows):
    return [len(r.cells) for r in rows]


class FakeClient:
    """Hace de la API de Anthropic. `replies` decide qué contesta cada modelo:
    'ok' (las celdas que pide el prompt, con texto «r<fila>c<celda>»), 'short' (una celda de menos en la primera fila),
    'boom' (excepción) o una función prompt → texto."""

    def __init__(self, replies: dict):
        self.replies = replies
        self.calls: list[tuple[str, list[int]]] = []
        self.extra: list[dict] = []          # parámetros además del mensaje (razonamiento)
        self.messages = self

    def create(self, model, max_tokens, messages, **extra):
        self.extra.append(extra)
        prompt = messages[0]["content"][1]["text"]
        assert messages[0]["content"][0]["source"]["media_type"] == "image/png"
        wanted = json.loads(re.search(r"de arriba abajo: (\[[^\]]*\])", prompt).group(1))
        self.calls.append((model, wanted))
        kind = self.replies.get(model, "ok")
        if kind == "boom":
            raise RuntimeError("endpoint caído")
        if callable(kind):
            text = kind(wanted)
        else:
            rows = [[f"r{i}c{j}" for j in range(n)] for i, n in enumerate(wanted)]
            if kind == "short":
                rows[0] = rows[0][:-1]
            text = "```json\n" + json.dumps({"rows": rows}) + "\n```"
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)],
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=50))


def grid_page(xs, ys, extra=None, size=(400, 300), ink=True, empty=()):
    """Página con una rejilla dibujada: verticales en xs, horizontales en ys (cada una de punta a punta).
    ink: un cuadradito negro en cada celda (tinta que no es texto del PDF), salvo en las de `empty` (fila, col)."""
    doc = pymupdf.open()
    page = doc.new_page(width=size[0], height=size[1])
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]), width=0.7)
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y), width=0.7)
    for (p, q) in extra or []:
        page.draw_line(p, q, width=0.7)
    if ink:
        for i, (ya, yb) in enumerate(zip(ys, ys[1:])):
            for j, (xa, xb) in enumerate(zip(xs, xs[1:])):
                if (i, j) not in empty:
                    cx, cy = (xa + xb) / 2, (ya + yb) / 2
                    page.draw_rect(pymupdf.Rect(cx - 1.5, cy - 1.5, cx + 1.5, cy + 1.5), color=None, fill=(0, 0, 0))
    return doc, page


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(vision.time, "sleep", lambda s: None)


# ---------------------------------------------------------------- estructura a partir de las líneas

def test_rejilla_regular():
    hs = [H(y, 0, 90) for y in (0, 10, 20, 30)]
    vs = [V(x, 0, 30) for x in (0, 30, 60, 90)]
    rows = vision.grid_rows(hs, vs, (0, 0, 90, 30))
    assert counts(rows) == [3, 3, 3]
    assert rows[1].cells == [(0, 30), (30, 60), (60, 90)]
    assert (rows[2].y0, rows[2].y1) == (20, 30)


def test_fila_de_titulo_sin_verticales_es_una_celda():
    hs = [H(y, 0, 90) for y in (0, 10, 20, 30)]
    vs = [V(0, 0, 30), V(90, 0, 30)] + [V(x, 10, 30) for x in (30, 60)]
    assert counts(vision.grid_rows(hs, vs, (0, 0, 90, 30))) == [1, 3, 3]


def test_bloques_con_columnas_distintas_en_la_misma_rejilla():
    # Lista de boquillas con dos bloques: arriba 2 columnas, abajo 3 (carcasa / techo en BP-T-710).
    hs = [H(y, 0, 90) for y in (0, 10, 20, 30, 40)]
    vs = [V(0, 0, 40), V(90, 0, 40), V(45, 0, 20), V(30, 20, 40), V(60, 20, 40)]
    assert counts(vision.grid_rows(hs, vs, (0, 0, 90, 40))) == [2, 2, 3, 3]


def test_el_margen_de_los_triangulos_de_revision_no_es_columna():
    # La caja llega hasta el marco de la hoja (x=-20); entre el marco y la tabla van los triángulos de revisión,
    # y uno de ellos alarga la línea de una fila. Ninguna línea horizontal cierra el margen: no es celda.
    hs = [H(y, 0, 90) for y in (0, 20, 30)] + [H(10, -20, 90)]
    vs = [V(-20, 0, 30)] + [V(x, 0, 30) for x in (0, 30, 60, 90)]
    rows = vision.grid_rows(hs, vs, (-20, 0, 90, 30))
    assert counts(rows) == [3, 3, 3]
    assert all(r.cells[0][0] == 0 for r in rows)


def test_el_hueco_entre_dos_tablas_apiladas_no_es_fila():
    # GAD_BP-T-710_rev1: entre la tabla de la carcasa y la del techo hay una franja en blanco con línea arriba,
    # abajo y a la derecha (el marco de la columna), pero no a la izquierda. El modelo no la ve como fila.
    hs = [H(y, 0, 90) for y in (0, 10, 20, 30, 40, 50)]
    vs = [V(90, 0, 50)] + [V(x, 0, 20) for x in (0, 30, 60)] + [V(x, 30, 50) for x in (0, 30, 60)]
    rows = vision.grid_rows(hs, vs, (0, 0, 90, 50))
    assert counts(rows) == [3, 3, 3, 3]
    assert [r.y0 for r in rows] == [0, 10, 30, 40]


def test_cabecera_de_dos_niveles_con_la_raya_del_grupo_son_dos_filas():
    # La raya bajo FLANGE solo cruza sus columnas (x 60-90) pero el modelo ve dos filas de cabecera.
    hs = [H(y, 0, 90) for y in (0, 20, 30, 40)] + [H(10, 60, 90)]
    vs = [V(x, 0, 40) for x in (0, 30, 60, 90)] + [V(75, 10, 40)]
    assert counts(vision.grid_rows(hs, vs, (0, 0, 90, 40))) == [3, 4, 4, 4]


def test_ancla_celda_combinada_escrita_en_la_fila_de_arriba_no_es_corrimiento():
    # ITEM ocupa las dos filas de la cabecera; el OCR lo sitúa en la de abajo y el modelo, como pide el prompt,
    # en la de arriba con la de abajo vacía.
    anchors = [a("ITEM", 25, 15)]
    assert vision.anchor_conflicts(ROWS3, [["ITEM", "FLANGE"], ["", "RTG"], ["N13", "150#"]], anchors) == set()


def test_ancla_con_un_valor_repetido_que_el_modelo_se_salta_no_marca_la_fila():
    anchors = [a("01", 75, 5), a("01", 75, 15), a("01", 75, 25)]
    got = [["A", "01"], ["B", ""], ["C", "01"]]
    assert vision.anchor_conflicts(ROWS3, got, anchors) == set()


def test_rayado_mas_bajo_que_una_fila_no_es_fila():
    hs = [H(y, 0, 90) for y in (0, 10, 11.5, 20)]       # doble línea a 1,5 pt: una sola separación
    vs = [V(x, 0, 20) for x in (0, 45, 90)]
    assert counts(vision.grid_rows(hs, vs, (0, 0, 90, 20))) == [2, 2]


def test_trozos_por_altura_y_por_numero_de_filas():
    rows = [vision.Row(i * 10.0, i * 10.0 + 10, [(0, 1), (1, 2)]) for i in range(7)]
    assert [len(c) for c in vision.chunks(rows, max_height=1000, max_rows=3)] == [3, 3, 1]
    assert [len(c) for c in vision.chunks(rows, max_height=25, max_rows=20)] == [2, 2, 2, 1]


# ---------------------------------------------------------------- respuesta del modelo

def test_respuesta_valida_con_bloque_de_codigo_y_limpieza():
    text = 'Aquí está:\n```json\n{"rows": [["N1", "6”", "."], ["  W.N.  ", null, "150#"]]}\n```'
    assert vision.parse_rows(text, [3, 3]) == [["N1", '6"', ""], ["W.N.", "", "150#"]]


@pytest.mark.parametrize("text", [
    '{"rows": [["a", "b"]]}',                    # falta una fila
    '{"rows": [["a", "b"], ["c"]]}',             # a una fila le falta una celda
    '{"rows": "a b"}',                           # no es una lista
    'no puedo leer la imagen',                   # no es JSON
    '{"rows": [["a", "b"], ["c", "d"]',          # JSON cortado
    '',
])
def test_respuesta_que_no_cuadra_con_la_rejilla(text):
    assert vision.parse_rows(text, [2, 2]) is None


@pytest.mark.parametrize("raw,clean", [(".", ""), ("-", ""), ("—", ""), (None, ""), (" 1 1/2\" ", '1 1/2"'),
                                        ("“A”", '"A"'), (12, "12")])
def test_limpieza_de_celdas(raw, clean):
    assert vision.clean_cell(raw) == clean


# ---------------------------------------------------------------- lector con un cliente falso

XS, YS = (50, 130, 210, 290), (50, 70, 90, 110, 130)
HAIKU, SONNET = "m-haiku", "m-sonnet"


def read(replies, xs=XS, ys=YS, empty=()):
    doc, page = grid_page(xs, ys, empty=empty)
    Hs, Vs = T.extract_segments(page.get_drawings())
    client = FakeClient(replies)
    tv = vision.TableVision(model=HAIKU, fallback=SONNET, client=client)
    res = tv.read_table(page, (xs[0], ys[0], xs[-1], ys[-1]), Hs, Vs)
    doc.close()
    return res, client


def test_haiku_lee_la_tabla_y_cada_texto_va_a_la_caja_de_su_celda():
    def answer(wanted):
        rows = [[f"r{i}c{j}" for j in range(n)] for i, n in enumerate(wanted)]
        rows[1][2] = "UNKNOWN"
        rows[2][0] = ""
        return json.dumps({"rows": rows})

    res, client = read({HAIKU: answer})
    assert [m for m, _ in client.calls] == [HAIKU]
    assert client.calls[0][1] == [3, 3, 3, 3]
    assert res.models == [HAIKU] and res.calls == 1 and res.failed == 0
    assert (res.input_tokens, res.output_tokens) == (1000, 50)
    assert res.unknown == 1
    by_text = {t: b for b, t in res.cells}
    assert "r1c2" not in by_text and "UNKNOWN" not in by_text and "r2c0" not in by_text   # sin valor
    assert len(res.cells) == 12 - 2
    x0, y0, x1, y1 = by_text["r3c1"]
    assert (round(x0), round(y0), round(x1), round(y1)) == (130, 110, 210, 130)
    assert [tuple(round(v) for v in a) for a in res.areas] == [(50, 50, 290, 130)]


def test_si_haiku_no_cuadra_lee_sonnet():
    res, client = read({HAIKU: "short", SONNET: "ok"})
    assert [m for m, _ in client.calls] == [HAIKU, SONNET]
    assert res.models == [SONNET] and res.calls == 2 and res.failed == 0
    assert len(res.cells) == 12


def test_si_no_cuadra_ninguno_la_tabla_se_queda_con_el_ocr():
    res, client = read({HAIKU: "short", SONNET: "short"})
    assert res.calls == 2 and res.failed == 1
    assert res.cells == [] and res.areas == [] and res.models == []


def test_texto_en_una_celda_vacia_de_la_imagen_no_vale_aunque_cuadre():
    # HDM_80V01 p10: Haiku partió una nota y metió el texto en la celda estrecha de revisión, que está vacía.
    def shifted(wanted):
        rows = [[f"r{i}c{j}" if (i, j) != (1, 2) else "" for j in range(n)] for i, n in enumerate(wanted)]
        rows[2][2] = "texto corrido"                   # (2, 2) no tiene tinta
        return json.dumps({"rows": rows})

    def right(wanted):
        return json.dumps({"rows": [[f"r{i}c{j}" if (i, j) != (2, 2) else "" for j in range(n)]
                                    for i, n in enumerate(wanted)]})

    res, client = read({HAIKU: shifted, SONNET: right}, empty=((2, 2),))
    assert [m for m, _ in client.calls] == [HAIKU, SONNET]
    assert res.models == [SONNET] and res.misplaced == 0          # Sonnet sin filas malas: vale entera
    assert "texto corrido" not in {t for _, t in res.cells}


YS10 = tuple(40 + 20 * i for i in range(11))                     # 10 filas


def test_si_los_dos_corren_una_fila_solo_esa_y_sus_vecinas_se_quedan_con_el_ocr():
    def shifted(wanted):
        rows = [[f"r{i}c{j}" for j in range(n)] for i, n in enumerate(wanted)]
        rows[6][1] = "corrido"                                   # (6, 1) no tiene tinta
        return json.dumps({"rows": rows})

    res, client = read({HAIKU: shifted, SONNET: shifted}, ys=YS10, empty=((6, 1),))
    assert [m for m, _ in client.calls] == [HAIKU, SONNET]
    assert res.models == [HAIKU] and res.misplaced == 3 and res.failed == 0   # filas 5, 6 y 7
    assert [(round(a[1]), round(a[3])) for a in res.areas] == [(40, 140), (200, 240)]
    assert not any(t.startswith(("r5", "r6", "r7")) or t == "corrido" for _, t in res.cells)


def test_si_corre_demasiadas_filas_el_trozo_se_queda_con_el_ocr():
    def scrambled(wanted):
        rows = [[f"r{i}c{j}" for j in range(n)] for i, n in enumerate(wanted)]
        for i in (1, 4, 7):
            rows[i][1] = "corrido"
        return json.dumps({"rows": rows})

    res, client = read({HAIKU: scrambled, SONNET: scrambled}, ys=YS10, empty=((1, 1), (4, 1), (7, 1)))
    assert res.failed == 1 and res.areas == [] and res.cells == []


def test_celda_que_ocupa_dos_filas_con_el_texto_abajo_no_es_texto_corrido():
    # El modelo pone el texto en la primera fila de la celda combinada (lo pide el prompt) y la tinta está en la
    # de abajo, que deja vacía.
    def merged(wanted):
        rows = [[f"r{i}c{j}" for j in range(n)] for i, n in enumerate(wanted)]
        rows[1][0], rows[2][0] = "N1", ""
        return json.dumps({"rows": rows})

    res, client = read({HAIKU: merged}, empty=((1, 0),))
    assert res.models == [HAIKU] and res.misplaced == 0


ROWS3 = [vision.Row(0, 10, [(0, 50), (50, 100)]), vision.Row(10, 20, [(0, 50), (50, 100)]),
         vision.Row(20, 30, [(0, 50), (50, 100)])]


def a(text, x, y):
    return (text, (x - 5, y - 2, x + 5, y + 2))


def test_ancla_del_ocr_detecta_una_fila_corrida():
    # El OCR lee NAMEPLATE en la fila 1; el modelo lo pone en la 2 (que está vacía) y deja la 1 con lo de la 0.
    anchors = [a("N13", 25, 5), a("NAMEPLATE", 75, 15)]
    got = [["N13", "FOAM"], ["N14", "LIQUID"], ["NP", "NAMEPLATE"]]
    assert vision.anchor_conflicts(ROWS3, got, anchors) == {1}


def test_ancla_del_ocr_detecta_una_columna_corrida():
    anchors = [a("ø305x8", 25, 15)]
    assert vision.anchor_conflicts(ROWS3, [["", ""], ["", "ø305x8"], ["", ""]], anchors) == {1}


def test_ancla_bien_colocada_o_mal_leida_no_marca_nada():
    anchors = [a("FOAM", 75, 5), a("150#", 25, 15), a("XQZ7", 75, 25), a("1", 25, 25)]
    got = [["N13", "FOAM INJECTION NOZZLES"], ["150#", "W.N."], ["150#", "R.F."]]
    assert vision.anchor_conflicts(ROWS3, got, anchors) == set()


def test_las_filas_corridas_y_sus_vecinas_se_descartan():
    assert vision.rows_to_drop({1}, 3) == {0, 1, 2}
    assert vision.rows_to_drop({0, 9}, 10) == {0, 1, 8, 9}


def test_si_el_endpoint_no_responde_se_prueba_el_siguiente():
    res, client = read({HAIKU: "boom", SONNET: "ok"})
    assert res.models == [SONNET] and res.calls == 2


def test_tabla_larga_se_lee_por_trozos(monkeypatch):
    monkeypatch.setattr(config, "VISION_MAX_ROWS", 3)
    res, client = read({})
    assert [w for _, w in client.calls] == [[3, 3, 3], [3]]
    assert len(res.areas) == 2 and len(res.cells) == 12


def test_tabla_demasiado_ancha_para_haiku_va_directa_a_sonnet(monkeypatch):
    # Si para que quepa hay que bajar de VISION_MIN_DPI, Haiku se salta (por debajo de 300 ppp descoloca columnas).
    monkeypatch.setattr(config, "TILE_MAX_PX", 600)
    res, client = read({})
    assert [m for m, _ in client.calls] == [SONNET]


def test_sin_rejilla_no_se_llama_al_modelo():
    res, client = read({}, xs=(50, 290), ys=(50, 130))    # un rectángulo: una fila de una celda
    assert client.calls == [] and res.calls == 0


# ---------------------------------------------------------------- paso por el preprocesado

def ocr(text, box):
    x0, y0, x1, y1 = box
    return P.RawSpan(text, box, 0.0, 0.0, 0, False, P.even_chars(text, box, 0.0), None, None,
                     "OCR_TESSERACT", "OCR", 0.6)


def test_el_ocr_de_la_tabla_se_cambia_por_la_lectura_y_se_respeta_el_texto_del_pdf():
    doc, page = grid_page(XS, YS)
    page.insert_text((60, 64), "MARK", fontsize=8)                  # celda (0, 0): texto bueno del PDF
    fixed = P.extract_spans(page)
    vis = [True] * len(fixed)
    inside = [ocr("N1", (140, 74, 160, 86)), ocr("6\"", (220, 74, 240, 86)), ocr("N2", (140, 94, 160, 106)),
              ocr("150", (220, 94, 240, 106)), ocr("8", (60, 114, 70, 126))]
    outside = ocr("NOTA 1", (60, 200, 120, 212))
    client = FakeClient({})
    reader = vision.TableVision(model=HAIKU, fallback=SONNET, client=client)
    res = preprocess.DocResult(doc_id="d")
    out = preprocess.read_tables_with_vision(page, page.get_drawings(), False, fixed, vis, inside + [outside],
                                             reader, 1, res)
    doc.close()
    assert outside in out
    assert not any(s in out for s in inside)                       # el OCR de dentro de la tabla se retira
    new = [s for s in out if s.source == vision.SOURCE]
    assert len(new) == 11                                          # 12 celdas menos la que ya tiene «MARK»
    assert all(s.decode == "OCR" and s.conf is None for s in new)
    assert all(len(s.words()) == 1 for s in new)                   # una «palabra» por celda, con su caja
    assert res.vision_calls == 1 and res.vision_tokens == (1000, 50)
    assert any("tabla leída con visión: 1 trozos (1 con Haiku), 11 celdas" in n for n in res.notes)


def test_tabla_sin_ocr_dentro_no_se_manda_al_modelo():
    doc, page = grid_page(XS, YS)
    for i, (x, y) in enumerate([(60, 64), (140, 64), (60, 84), (140, 84), (220, 104)]):
        page.insert_text((x, y), f"T{i}", fontsize=8)
    fixed = P.extract_spans(page)
    client = FakeClient({})
    reader = vision.TableVision(model=HAIKU, fallback=SONNET, client=client)
    outside = ocr("NOTA 1", (60, 200, 120, 212))
    res = preprocess.DocResult(doc_id="d")
    out = preprocess.read_tables_with_vision(page, page.get_drawings(), False, fixed, [True] * len(fixed),
                                             [outside], reader, 1, res)
    doc.close()
    assert out == [outside] and client.calls == []


def test_si_la_lectura_no_cuadra_la_pagina_se_queda_con_su_ocr():
    doc, page = grid_page(XS, YS)
    inside = [ocr(t, (x, y, x + 20, y + 12)) for t, x, y in
              [("A", 60, 54), ("B", 140, 54), ("C", 60, 74), ("D", 140, 74), ("E", 220, 94)]]
    reader = vision.TableVision(model=HAIKU, fallback=SONNET, client=FakeClient({HAIKU: "short", SONNET: "short"}))
    res = preprocess.DocResult(doc_id="d")
    out = preprocess.read_tables_with_vision(page, page.get_drawings(), False, [], [], inside, reader, 1, res)
    doc.close()
    assert out == inside
    assert any("no cuadra con la rejilla" in n for n in res.notes)


# ---------------------------------------------------------------- consola

def test_etiqueta_de_la_consola(monkeypatch):
    from vellum.fase01_ingesta.cli import _vision_label
    assert _vision_label("none", "none") == ("con el OCR (sin visión)", None)
    monkeypatch.setattr(vision, "session_error", lambda: "sin sesión")
    label, err = _vision_label("haiku", "none")
    assert "Haiku a 300 ppp" in label and err == "sin sesión"


def test_la_transcripcion_va_con_esfuerzo_bajo():
    """Con el razonamiento por defecto de los modelos 5.5 la respuesta se cortaba en VISION_MAX_TOKENS."""
    client = FakeClient({})
    vision.TableVision(client=client).ask("anthropic/claude-haiku-5.5", b"png", [2, 2])
    assert client.extra == [{"output_config": {"effort": "low"}}]
    assert config.VISION_MAX_TOKENS >= 16000

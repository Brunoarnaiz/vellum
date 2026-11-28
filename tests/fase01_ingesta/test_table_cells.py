"""silver.table_cells: una fila por celda de cada tabla detectada (migración 0106)."""

import pymupdf

from vellum.fase01_ingesta.preprocesado.documento import process_document
from vellum.fase01_ingesta.tablas import cell_number, cell_rows, detect_tables, header_unit, value_state

XS = [100, 180, 260, 340, 420]          # 4 columnas de 80 pt
YS = [100, 116, 132, 148, 164]          # 4 filas de 16 pt
CELLS = [["NOZZLE MARK", "SIZE", "RATING", "ELEV. (mm)"],
         ["N1", '6"', "300#", "3200"],
         ["N2", '4"', "150#", "HOLD"],
         ["N3", '2"', "300#", ""]]


def _grid(xs, ys) -> list[dict]:
    """Rejilla de líneas como la devuelve page.get_drawings()."""
    items = [("l", pymupdf.Point(xs[0], y), pymupdf.Point(xs[-1], y)) for y in ys]
    items += [("l", pymupdf.Point(x, ys[0]), pymupdf.Point(x, ys[-1])) for x in xs]
    return [{"rect": pymupdf.Rect(xs[0], ys[0], xs[-1], ys[-1]), "fill": None, "items": items}]


def _words(xs, ys, cells) -> list[dict]:
    out = []
    for ri, row in enumerate(cells):
        for ci, text in enumerate(row):
            x = xs[ci] + 4
            for w in text.split():
                out.append({"text": w, "bbox": (x, ys[ri] + 3, x + 6 * len(w), ys[ri] + 11), "angle": 0})
                x += 6 * len(w) + 3
    return out


def test_estado_del_valor():
    assert value_state("") == "EMPTY" and value_state("   ") == "EMPTY"
    assert value_state("HOLD") == value_state("(HOLD)") == value_state('6" HOLD') == "HOLD"
    assert value_state("TBD") == value_state("TO BE DEFINED BY CLIENT") == value_state("por definir") == "TBD"
    assert value_state("N/A") == value_state("-") == value_state("—") == "NOT_APPLICABLE"
    assert value_state("3200") == value_state("N1") == "VALUE"


def test_unidad_de_la_cabecera_y_numero_de_la_celda():
    assert header_unit("ELEV. (mm)") == "mm"
    assert header_unit("ORIENT. (°)") == "°"
    assert header_unit("SIZE (INCH)") == '"'
    assert header_unit("NOZZLE MARK") is None and header_unit(None) is None
    assert cell_number("0", None) == (0.0, None)          # una cifra en una celda también es un valor
    assert cell_number("2", None) == (2.0, None)
    assert cell_number("90°", None) == (90.0, "°")
    assert cell_number('6"', None) == (6.0, '"')
    assert cell_number('12" [DN 300]', None) == (12.0, '"')     # tamaño al principio, aunque siga texto
    assert cell_number('1 1/2" x 3/4"', None) == (1.5, '"')
    assert cell_number("300#", None) == (300.0, "#")
    assert cell_number("N1", None) == (None, None)
    assert cell_number("TBD", None) == (None, None)


def test_celdas_de_una_rejilla():
    tables = detect_tables(_grid(XS, YS), _words(XS, YS, CELLS), 595, 842, is_drawing=False)
    assert len(tables) == 1
    t = tables[0]
    assert t.cells == CELLS and t.header_levels == 1
    rows = cell_rows(t, None)
    assert len(rows) == 16, "también las celdas vacías"
    by = {(r["row_idx"], r["col_idx"]): r for r in rows}

    head = by[(0, 0)]
    assert head["is_header"] and head["row_key"] is None and head["column_role"] == "MARK"
    assert head["numeric_value"] is None

    elev = by[(1, 3)]
    assert elev["column_role"] == "ELEVATION" and elev["header_text"] == "ELEV. (mm)"
    assert elev["row_key"] == "N1" and elev["value_state"] == "VALUE"
    assert (elev["numeric_value"], elev["unit_hint"]) == (3200.0, "mm")     # la unidad sale de la cabecera
    assert elev["bbox_pt"] == (340, 116, 420, 132)
    assert (by[(1, 1)]["numeric_value"], by[(1, 1)]["unit_hint"]) == (6.0, '"')
    assert (by[(1, 2)]["numeric_value"], by[(1, 2)]["unit_hint"]) == (300.0, "#")

    assert by[(2, 3)]["value_state"] == "HOLD" and by[(2, 3)]["numeric_value"] is None
    assert by[(3, 3)]["value_state"] == "EMPTY" and by[(3, 3)]["text"] == "" and by[(3, 3)]["row_key"] == "N3"
    assert all(r["row_span"] == 1 and r["col_span"] == 1 for r in rows)

    # Las celdas cubren la tabla entera, sin huecos ni solapes.
    x0, y0, x1, y1 = t.bbox
    area = sum((b[2] - b[0]) * (b[3] - b[1]) for b in (r["bbox_pt"] for r in rows))
    assert abs(area - (x1 - x0) * (y1 - y0)) < 1e-6
    assert all(x0 <= r["bbox_pt"][0] < r["bbox_pt"][2] <= x1 and y0 <= r["bbox_pt"][1] < r["bbox_pt"][3] <= y1
               for r in rows)


def test_preprocesado_escribe_las_celdas_enlazadas_a_sus_fragmentos(tmp_path):
    pdf = tmp_path / "TEST-V-001_DS_rev0.pdf"
    with pymupdf.open() as d:
        page = d.new_page(width=595, height=842)
        for y in YS:
            page.draw_line((XS[0], y), (XS[-1], y), width=0.8)
        for x in XS:
            page.draw_line((x, YS[0]), (x, YS[-1]), width=0.8)
        for ri, row in enumerate(CELLS):
            for ci, text in enumerate(row):
                if text:
                    page.insert_text((XS[ci] + 4, YS[ri] + 12), text, fontsize=8)
        d.save(pdf)

    doc = {"doc_id": "doc_prueba", "tag": "TEST-V-001", "rev": 0, "doc_type_hint": "DATASHEET"}
    res = process_document(doc, str(pdf), str(tmp_path / "out"), "v1", with_tiles=False,
                           ocr_engine="none")
    assert res.error is None, res.error
    assert len(res.tables) == 1
    table = res.tables[0]
    assert len(res.cells) == table["n_rows"] * table["n_cols"] == 16

    ids = [c["cell_id"] for c in res.cells]
    assert len(set(ids)) == len(ids)
    assert all(c["table_id"] == table["table_id"] and c["page_id"] == table["page_id"] for c in res.cells)
    assert ids[0] == f"{table['table_id']}_r00_c00"

    spans = {s["span_id"]: s for s in res.spans}
    by = {(c["row_idx"], c["col_idx"]): c for c in res.cells}
    for c in res.cells:
        assert set(c["span_ids"]) <= set(spans), "span_ids apuntan a text_spans del mismo documento"
        assert c["method"] == "PDF_TEXT"
        assert c["text"] == table["cells"][c["row_idx"]][c["col_idx"]]
        assert bool(c["span_ids"]) == bool(c["text"])
        assert set(c["bbox_pt"]) == {"x0", "y0", "x1", "y1"}
    elev = by[(1, 3)]
    assert " ".join(spans[s]["text"] for s in elev["span_ids"]) == "3200"
    assert elev["row_key"] == "N1" and elev["numeric_value"] == 3200.0 and elev["unit_hint"] == "mm"
    assert by[(2, 3)]["value_state"] == "HOLD"


def test_rejilla_sin_leer_de_un_plano_no_parte_el_texto(tmp_path):
    """Una rejilla de un plano sin tipo ni papel de columna (geometría del dibujo, GAD_BF-C-0001_rev2) se guarda, pero
    no trocea los fragmentos: «- 1400 TO T.L.» sigue entero en text_spans y sus celdas siguen enlazadas a él."""
    xs = [100, 160, 220, 280, 340, 400, 460]     # 6 columnas
    ys = [100, 116, 132, 148, 164]               # 4 filas
    labels = [["VORTEX", "BREAKER", "SECTOR", "LUG", "PLATE", "RING"],
              ["MANHOLE", "COVER", "DAVIT", "HINGE", "BOLT", "NUT"],
              ["HEAD", "", "BOCA", "DE", "HOMBRE", "PAD"],
              ["SKIRT", "OPENING", "VENT", "DRAIN", "ACCESS", "BASE"]]
    pdf = tmp_path / "TEST-C-001_GAD_rev0.pdf"
    with pymupdf.open() as d:
        page = d.new_page(width=842, height=595)
        for y in ys:
            page.draw_line((xs[0], y), (xs[-1], y), width=0.8)
        for x in xs:
            page.draw_line((x, ys[0]), (x, ys[-1]), width=0.8)
        for ri, row in enumerate(labels):
            for ci, text in enumerate(row):
                if text:
                    page.insert_text((xs[ci] + 4, ys[ri] + 12), text, fontsize=8)
        # una cota que cruza la línea x=160: el signo queda en una casilla y el número en la siguiente
        page.insert_text((xs[1] - 8, ys[2] + 12), "- 1400 TO T.L.", fontsize=8)
        d.save(pdf)

    doc = {"doc_id": "doc_plano", "tag": "TEST-C-001", "rev": 0, "doc_type_hint": "GA"}
    res = process_document(doc, str(pdf), str(tmp_path / "out"), "v1", with_tiles=False,
                           ocr_engine="none")
    assert res.error is None, res.error
    assert len(res.tables) == 1, "la rejilla se sigue guardando como tabla"
    table = res.tables[0]
    assert table["table_kind_guess"] == "UNKNOWN" and set(table["column_roles"]) == {"UNKNOWN"}
    texts = [s["text"] for s in res.spans]
    assert "- 1400 TO T.L." in texts, texts
    assert "-" not in texts and "1400 TO T.L." not in texts
    whole = next(s["span_id"] for s in res.spans if s["text"] == "- 1400 TO T.L.")
    linked = [c for c in res.cells if whole in c["span_ids"]]
    assert len(linked) == 2, "las dos casillas que toca la cota siguen enlazadas al fragmento entero"

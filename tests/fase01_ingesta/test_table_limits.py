"""Tablas anidadas, celdas combinadas y marca de fila (los tres límites que tenía silver.table_cells)."""

import pymupdf

from vellum.fase01_ingesta.tablas import cell_rows, detect_tables, row_mark


def _seg(x0, y0, x1, y1):
    return ("l", pymupdf.Point(x0, y0), pymupdf.Point(x1, y1))


def _drawing(items) -> list[dict]:
    xs = [p.x for it in items for p in it[1:]]
    ys = [p.y for it in items for p in it[1:]]
    return [{"rect": pymupdf.Rect(min(xs), min(ys), max(xs), max(ys)), "fill": None, "items": items}]


def _grid(xs, ys, skip_v=(), skip_h=()):
    """Rejilla dibujada tramo a tramo. skip_v: (columna de la línea, fila) que no se dibuja; skip_h: (fila de la
    línea, columna)."""
    items = []
    for j, x in enumerate(xs):
        items += [_seg(x, ys[r], x, ys[r + 1]) for r in range(len(ys) - 1) if (j, r) not in skip_v]
    for i, y in enumerate(ys):
        items += [_seg(xs[c], y, xs[c + 1], y) for c in range(len(xs) - 1) if (i, c) not in skip_h]
    return items


def _word(text, x, y):
    return {"text": text, "bbox": (x, y, x + 6 * len(text), y + 8), "angle": 0}


def _fill(xs, ys, cells) -> list[dict]:
    out = []
    for ri, row in enumerate(cells):
        for ci, text in enumerate(row):
            x = xs[ci] + 4
            for w in text.split():
                out.append(_word(w, x, ys[ri] + 4))
                x += 6 * len(w) + 3
    return out


def test_marca_de_la_fila():
    assert row_mark("N1") == "N1" and row_mark("") is None and row_mark(" - ") is None
    assert row_mark("sv1/2|") == "SV1/2"                                    # basura del OCR en el borde
    assert row_mark("781 PROCESS GAS 1ST STAGE INLET") == "781"             # marca + descripción
    assert row_mark("GAS 1ST OUTLET 782 PROCESS STAGE") == "782"            # da igual dónde caiga la marca
    assert row_mark("N16/N17") == "N16/N17" and row_mark("L7 L8 P1") == "L7 L8 P1"
    assert row_mark("A1 INLET") == "A1"
    assert row_mark("NOZZLE LOADS SHOWN FORCES AND MOMENTS") is None        # una nota no es una marca
    assert row_mark("NOZZLE") is None and row_mark("MDMT") is None          # ni una palabra suelta sin cifras
    assert row_mark("MH") == "MH" and row_mark("A") == "A"


def test_primera_marca_de_una_tabla_cortada_sin_cabecera_no_se_pierde():
    from vellum.fase01_ingesta.tablas import finish_table, header_levels

    xs, ys = [100, 180, 260, 340, 420, 500], [100, 116, 132, 148]
    cells = [["N6", '4"', "VENTILATION NOZZLE", "150#", "WN"],
             ["N7", '2"', "VENT", "150#", "WN"],
             ["N8", '6"', "INLET", "300#", "WN"]]
    assert header_levels(cells) == 0
    (t,) = detect_tables(_drawing(_grid(xs, ys)), _fill(xs, ys, cells), 595, 842, is_drawing=False)
    finish_table(t, "NOZZLES MECHANICAL INFORMATION")
    assert t.header_levels == 0 and t.header == [""] * 5
    assert t.column_roles == ["MARK", "SIZE", "UNKNOWN", "RATING", "TYPE"]
    rows = cell_rows(t, None)
    assert not any(r["is_header"] for r in rows)
    assert [r["row_key"] for r in rows if r["col_idx"] == 1] == ["N6", "N7", "N8"]
    assert rows[1]["numeric_value"] == 4.0
    assert header_levels([["ITEM Nº", "81V01"], ["Design Code:", "ASME"]]) == 1
    assert header_levels([["", "01", "WEIGHT TABLE (Kgs.)"], ["", "", "EMPTY WEIGHT"]]) == 1
    assert header_levels([["1", "", ""], ["", "NOTES", "MATERIALS"], ["2", "Note", "Text"]]) == 2


def test_tabla_sin_cabecera_no_inventa_papeles_de_su_ultima_fila():
    xs, ys = [100, 180, 260, 340], [100, 116, 132]
    cells = [["N6", "1", "2"], ["ELEVATION", "TYPE", "SERVICE"]]
    (t,) = detect_tables(_drawing(_grid(xs, ys)), _fill(xs, ys, cells), 595, 842, is_drawing=False)
    assert t.header_levels == 0 and t.column_roles == ["UNKNOWN"] * 3


def test_tres_marcas_sin_linea_entre_ellas_no_son_una_celda():
    xs, ys = [100, 180, 260, 340], [100, 116, 132, 148, 164]
    cells = [["MARK", "SIZE", "RATING"], ["N2", '6"', "300#"], ["N3", '4"', "150#"], ["N4", '2"', "300#"]]
    # Faltan las líneas y=132 e y=148 solo en la columna de marcas: cada marca sigue en su fila.
    drawings = _drawing(_grid(xs, ys, skip_h={(2, 0), (3, 0)}))
    (t,) = detect_tables(drawings, _fill(xs, ys, cells), 595, 842, is_drawing=False)
    assert t.cell_spans == {} and t.cells == cells
    assert [r["row_key"] for r in cell_rows(t, None) if r["col_idx"] == 2] == [None, "N2", "N3", "N4"]


def test_el_rotulo_de_todo_el_ancho_es_titulo_y_decide_el_tipo():
    from vellum.fase01_ingesta.tablas import table_kind
    xs, ys = [100, 220, 300, 380], [100, 116, 132, 148, 164]
    cells = [["", "", ""], ["FABRICATION", "1487", "Shell"], ["TRANSPORT", "1545", "Heads"], ["OPERATING", "2100", "Full"]]
    words = _fill(xs, ys, cells) + [_word("WEIGHT", 190, 104), _word("SUMMARY", 229, 104), _word("TABLE", 274, 104)]
    # La fila 0 no tiene separadores: el rótulo ocupa las tres columnas.
    (t,) = detect_tables(_drawing(_grid(xs, ys, skip_v={(1, 0), (2, 0)})), words, 595, 842, is_drawing=False)
    assert t.cell_spans == {(0, 0): (1, 3)} and t.inner_title == "WEIGHT SUMMARY TABLE"
    assert t.header == ["", "", ""], "el título no es cabecera de ninguna columna"
    assert table_kind(t, None) == "WEIGHTS"
    assert cell_rows(t, None)[0]["bbox_pt"] == (100, 100, 380, 116)


def test_una_frase_que_cruza_la_linea_que_falta_si_es_una_celda():
    xs, ys = [100, 180, 260, 340], [100, 116, 132, 148]
    cells = [["", "", ""], ["MARK", "SIZE", "RATING"], ["N1", '6"', "300#"]]
    words = _fill(xs, ys, cells) + [_word("FORCES", 215, 104), _word("ON", 254, 104), _word("NOZZLES", 269, 104)]
    # «FORCES ON NOZZLES» está centrado sobre SIZE y RATING: falta x=260 en la fila 0 y «ON» la pisa.
    (t,) = detect_tables(_drawing(_grid(xs, ys, skip_v={(2, 0)})), words, 595, 842, is_drawing=False)
    assert t.cell_spans == {(0, 1): (1, 2)} and t.cells[0] == ["", "FORCES ON NOZZLES", ""]
    assert t.header == ["MARK", "FORCES ON NOZZLES / SIZE", "FORCES ON NOZZLES / RATING"]


def test_una_palabra_es_de_una_sola_tabla_la_mas_pequena():
    oxs, oys = [50, 300, 550], [50, 150, 250, 350, 450]
    ixs, iys = [320, 400, 480], [160, 190, 220]                             # rejilla dentro de la casilla (1, 1)
    outer = [["Purchaser", "ACME"], ["Tank", ""], ["Code", "API"], ["Roof", "Cone"]]
    inner = [["N1", "150#"], ["N2", "300#"]]
    words = _fill(oxs, oys, outer) + _fill(ixs, iys, inner)
    drawings = _drawing(_grid(oxs, oys)) + _drawing(_grid(ixs, iys))
    tables = detect_tables(drawings, words, 600, 800, is_drawing=False)
    assert len(tables) == 2
    big, small = sorted(tables, key=lambda t: -(t.bbox[2] - t.bbox[0]))
    assert small.cells == inner
    assert not set(big.word_cells) & set(small.word_cells), "ninguna palabra en dos tablas"
    assert all("N1" not in c and "150#" not in c for row in big.cells for c in row)
    assert len(big.word_cells) + len(small.word_cells) == len(words)


def test_cabecera_combinada_y_marca_que_ocupa_dos_filas():
    xs, ys = [100, 180, 260, 340, 420], [100, 116, 132, 148, 164, 180]
    cells = [["", "NOZZLE DATA", "", ""],
             ["MARK", "SIZE", "RATING", "ELEV. (mm)"],
             ["N1", '6"', "300#", "3200"],
             ["", '4"', "150#", "3300"],
             ["N2", '2"', "300#", "HOLD"]]
    # NOZZLE DATA tapa SIZE y RATING: falta la línea x=260 en la fila 0. N1 ocupa las filas 2 y 3: falta y=148 en la columna 0.
    drawings = _drawing(_grid(xs, ys, skip_v={(2, 0)}, skip_h={(3, 0)}))
    (t,) = detect_tables(drawings, _fill(xs, ys, cells), 595, 842, is_drawing=False)
    assert t.cell_spans == {(0, 1): (1, 2), (2, 0): (2, 1)}
    assert t.header_levels == 2
    assert t.header == ["MARK", "NOZZLE DATA / SIZE", "NOZZLE DATA / RATING", "ELEV. (mm)"]
    assert t.column_roles == ["MARK", "SIZE", "RATING", "ELEVATION"]       # SIZE debajo de NOZZLE DATA no es MARK

    rows = cell_rows(t, None)
    by = {(r["row_idx"], r["col_idx"]): r for r in rows}
    assert len(rows) == 5 * 4 - 2, "las posiciones tapadas no se escriben"
    assert (0, 2) not in by and (3, 0) not in by
    head = by[(0, 1)]
    assert (head["row_span"], head["col_span"]) == (1, 2) and head["bbox_pt"] == (180, 100, 340, 116)
    mark = by[(2, 0)]
    assert (mark["row_span"], mark["col_span"]) == (2, 1) and mark["bbox_pt"] == (100, 132, 180, 164)
    assert by[(3, 3)]["row_key"] == "N1" and by[(3, 3)]["numeric_value"] == 3300.0   # la subfila hereda la marca
    assert by[(4, 3)]["row_key"] == "N2" and by[(4, 3)]["value_state"] == "HOLD"
    assert all((r["row_span"], r["col_span"]) == (1, 1) for k, r in by.items() if k not in ((0, 1), (2, 0)))


def test_una_linea_que_solo_esta_en_la_cabecera_no_combina_las_filas_de_datos():
    xs, ys = [100, 180, 260, 340], [100, 116, 132, 148, 164, 180]
    cells = [["MARK", "SIZE", "RATING"], ["N1", '6"', "300#"], ["N2", '4"', "150#"], ["N3", '2"', "300#"],
             ["N4", '2"', "150#"]]
    # La línea x=260 solo está dibujada en la cabecera (1 fila de 5): no es un separador de la tabla.
    drawings = _drawing(_grid(xs, ys, skip_v={(2, r) for r in range(1, 5)}))
    (t,) = detect_tables(drawings, _fill(xs, ys, cells), 595, 842, is_drawing=False)
    assert t.cell_spans == {} and t.cells == cells
    assert len(cell_rows(t, None)) == 15


def test_row_key_es_la_marca_y_nunca_la_etiqueta():
    from vellum.fase01_ingesta.tablas import Table, refine_roles
    cells = [["Pos. DESIGNATION", "DN"], ["781 PROCESS GAS INLET", '20"'], ["Design Code:", "ASME"]]
    t = Table((0, 0, 1, 1), cells, 1, cells[0], ["MARK", "SIZE"], "NOZZLE_SCHEDULE", 0, 0.9)
    assert [r["row_key"] for r in cell_rows(t, None) if r["col_idx"] == 1] == [None, "781", None]
    t.kind = "DESIGN_DATA"           # en cualquier tabla row_key es la marca, no el texto de la celda
    assert [r["row_key"] for r in cell_rows(t, None) if r["col_idx"] == 1] == [None, "781", None]
    # Hoja de datos: la columna de etiquetas (ITEM Nº encima) no trae marcas, así que no es MARK ni da row_key
    # (antes salían «Joint efficiency», «35 °C»…).
    sheet = [["ITEM Nº", "81V01"], ["Design Code:", "ASME VIII"], ["Joint efficiency", "1.0"], ["PWHT:", "AS PER CODE"],
             ["Radiography:", "FULL"]]
    t2 = Table((0, 0, 1, 1), sheet, 1, sheet[0], ["MARK", "UNKNOWN"], "DESIGN_DATA", 0, 0.9)
    refine_roles(t2)
    assert t2.column_roles[0] != "MARK"
    assert all(r["row_key"] is None for r in cell_rows(t2, None))

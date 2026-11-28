"""Dos tablas apiladas sin hueco en un plano: el bloque junto se rechaza por poco relleno y se prueban por separado
los grupos de filas que comparten columnas (GAD_BW-C-0001_rev2: lista de documentos encima de las cargas en la
base de apoyo, que se perdían)."""

from __future__ import annotations

import pymupdf

from vellum.fase01_ingesta import tablas as T


def line(p, q):
    return {"items": [("l", pymupdf.Point(*p), pymupdf.Point(*q))], "rect": pymupdf.Rect(*p, *q), "fill": None}


def word(text, x0, x1, y):
    return {"text": text, "bbox": (x0, y - 3, x1, y + 3), "angle": 0}


def stacked():
    dr, words = [], []
    ys_top = [100 + 10 * i for i in range(17)]                   # 16 filas de una celda (lista de documentos)
    ys_low = [270 + 10 * i for i in range(7)]                    # rótulo + 6 filas de cargas
    for y in ys_top + [260] + ys_low:
        dr.append(line((100, y), (400, y)))
    dr += [line((100, 100), (100, 330)), line((400, 100), (400, 330))]
    dr.append(line((300, 100), (300, 260)))                      # columna del número de documento (vacía)
    for x in (160, 220, 280, 340):
        dr.append(line((x, 270), (x, 330)))
    for i, (a, b) in enumerate(zip(ys_top, ys_top[1:])):
        words.append(word(f"DRAWING{i}", 110, 200, (a + b) / 2))
    words.append(word("LOADS", 110, 150, 265))
    words += [word(t, x0, x0 + 30, 275) for t, x0 in (("SEISMIC", 165), ("WIND", 285))]
    words += [word(t, x0, x0 + 30, 285) for t, x0 in (("CONDITION", 105), ("V", 165), ("M", 225), ("V", 285),
                                                       ("M", 345))]
    for k, (a, b) in enumerate(zip(ys_low[2:], ys_low[3:])):
        y = (a + b) / 2
        words.append(word(f"CASE{k}", 105, 150, y))
        words += [word(str(1000 + 10 * k + j), x0, x0 + 30, y) for j, x0 in enumerate((165, 225, 285, 345))]
    return dr, words


def test_la_tabla_de_cargas_no_se_pierde_por_ir_pegada_a_una_lista():
    # (con una etiqueta de cabecera, como la tabla real: sin ninguna, más del 60 % de números la haría pasar por
    # una rejilla de cotas, que es otra regla)
    dr, words = stacked()
    tabs = T.detect_tables(dr, words, 1200, 900, True)
    loads = [t for t in tabs if any("1000" in c for row in t.cells for c in row)]
    assert len(loads) == 1
    t = loads[0]
    assert t.bbox[1] >= 259 and len(t.cells[0]) == 5
    assert ["CASE0", "1000", "1001", "1002", "1003"] in t.cells
    assert not any("DRAWING3" in c for row in t.cells for c in row)


def test_sin_partir_el_bloque_se_perderia(monkeypatch):
    from vellum.fase01_ingesta.tablas import rejilla
    monkeypatch.setattr(rejilla, "_row_groups", lambda hs, vs, ys: [])
    dr, words = stacked()
    assert not any(any("1000" in c for row in t.cells for c in row) for t in T.detect_tables(dr, words, 1200, 900, True))


def test_una_tabla_aceptada_no_se_parte():
    dr, words = stacked()
    low = [w for w in words if w["bbox"][1] > 255]
    tabs = T.detect_tables([d for d in dr if d["rect"].y0 >= 260 or d["rect"].y1 > 300], low, 1200, 900, True)
    assert len([t for t in tabs if any("1000" in c for row in t.cells for c in row)]) == 1

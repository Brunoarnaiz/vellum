"""La división por celdas conserva una única línea de origen con su texto y posición."""

import pymupdf
import pytest

from vellum.fase01_ingesta.preprocesado import paginas as P
from vellum.fase01_ingesta.preprocesado.documento import process_document


@pytest.mark.parametrize("source,decode,raw", [
    ("PDF_TEXT", "NONE", None),
    ("PDF_TEXT", "FONT_MAP_FIX", "codigos originales de fuente rota"),
    ("OCR_TESSERACT", "OCR", None),
    ("AZURE_DI", "OCR", None),
])
def test_corte_conserva_linea_y_no_duplica_evidencia(tmp_path, monkeypatch, source, decode, raw):
    xs, ys = [100, 180, 260, 340], [100, 116, 132, 148]
    cells = [["MARK", "SIZE", "RATING"], ["N1", '6"', "300#"], ["N1", '6"', "300#"]]
    lines = []
    pdf = tmp_path / "lineas.pdf"
    with pymupdf.open() as d:
        page = d.new_page(width=595, height=842)
        for x in xs:
            page.draw_line((x, ys[0]), (x, ys[-1]))
        for y in ys:
            page.draw_line((xs[0], y), (xs[-1], y))
        for ri, row in enumerate(cells):
            chars = []
            for ci, text in enumerate(row):
                box = (xs[ci] + 4, ys[ri] + 3, xs[ci] + 4 + 5 * len(text), ys[ri] + 11)
                if chars:
                    chars.append((" ", box))
                chars.extend(P.even_chars(text, box, 0))
                page.insert_text((box[0], box[3]), text, fontsize=8)
            lines.append(P.RawSpan(" ".join(row), (104, ys[ri] + 3, 289, ys[ri] + 11), 0, 8, 0, False,
                                   chars, raw=raw, source=source, decode=decode))
        d.save(pdf)
    # Controlamos la agrupación de la capa de texto: una línea completa atraviesa las tres columnas.
    monkeypatch.setattr(P, "extract_spans", lambda page: lines)
    result = process_document({"doc_id": "doc", "tag": "V1", "rev": 1, "doc_type_hint": "DATASHEET"},
                              str(pdf), str(tmp_path / "out"), "/local/derived", False, "none")
    assert result.error is None, result.error
    assert len(result.tables) == 1 and len(result.spans) == 9
    assert [s["text"] for s in result.spans] == [v for row in cells for v in row]
    by_id = {s["span_id"]: s for s in result.spans}
    assert len(by_id) == 9
    assert all(len(c["span_ids"]) == 1 and by_id[c["span_ids"][0]]["text"] == c["text"]
               for c in result.cells)
    for ri, line in enumerate(lines):
        fragments = result.spans[ri * 3:ri * 3 + 3]
        original = fragments[0]["original_span"]
        assert all(s["original_span"] == original for s in fragments)
        assert original["text"] == line.text
        expected_raw = (raw or line.text) if source == "PDF_TEXT" else None
        assert original["text_raw"] == expected_raw
        assert original["bbox_pt"] == dict(zip(("x0", "y0", "x1", "y1"), line.bbox))
        assert all(s["source"] == source and s["decode_method"] == decode for s in fragments)
    assert result.spans[3]["original_span"]["line_id"] != result.spans[6]["original_span"]["line_id"], \
        "dos líneas iguales en lugares distintos no se confunden"

    # La estructura anidada va en la columna jsonb text_spans.original_span y vuelve igual del almacén.
    from vellum.core.almacen import AlmacenLocal
    from vellum.core.almacen.esquema import leer_esquema

    assert leer_esquema()["text_spans"].columnas["original_span"] == "jsonb"
    db = AlmacenLocal(tmp_path / "almacen")
    db.guardar("text_spans", result.spans, "span_id")
    back = {r["span_id"]: r["original_span"] for r in db.leer("text_spans", ["span_id", "original_span"])}
    assert back == {r["span_id"]: r["original_span"] for r in result.spans}

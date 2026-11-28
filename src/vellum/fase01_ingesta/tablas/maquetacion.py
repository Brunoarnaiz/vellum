"""Tablas que da el modelo de maquetación de Azure Document Intelligence, cuando la rejilla no las tiene."""

from __future__ import annotations

from .cabecera import column_role, header_levels
from .modelo import Table

# ---------------------------------------------------------------- tablas del modelo de maquetación

def table_from_layout(lt, words: list[dict]) -> Table | None:
    """Tabla del modelo de maquetación de Azure (ocr.LayoutTable) → Table, con el texto de cada celda tal como lo
    da el servicio. Sirve donde no hay rejilla de líneas que seguir: tablas pegadas como imagen y páginas
    escaneadas. `words` son las palabras de la página: las que caen en una celda quedan enlazadas a ella."""
    if lt.n_rows < 2 or lt.n_cols < 2:
        return None
    cells = [[""] * lt.n_cols for _ in range(lt.n_rows)]
    boxes: dict[tuple[int, int], tuple] = {}
    spans: dict[tuple[int, int], tuple[int, int]] = {}
    header_rows = set()
    for c in lt.cells:
        if not (0 <= c.row < lt.n_rows and 0 <= c.col < lt.n_cols):
            continue
        cells[c.row][c.col] = " ".join(c.text.replace(":selected:", "").replace(":unselected:", "").split())
        if c.bbox:
            boxes[(c.row, c.col)] = tuple(round(v, 2) for v in c.bbox)
        if c.row_span > 1 or c.col_span > 1:
            spans[(c.row, c.col)] = (c.row_span, c.col_span)
        if c.kind == "columnHeader":
            header_rows.update(range(c.row, c.row + c.row_span))
    if sum(1 for row in cells for v in row if v) < 4:
        return None
    marked = 0
    while marked in header_rows:
        marked += 1
    levels = marked or header_levels(cells)
    header = [" / ".join(cells[i][j] for i in range(levels) if cells[i][j]) for j in range(lt.n_cols)]
    word_cells: dict[int, tuple[int, int]] = {}
    x0, y0, x1, y1 = lt.bbox
    for k, w in enumerate(words):
        cx, cy = (w["bbox"][0] + w["bbox"][2]) / 2, (w["bbox"][1] + w["bbox"][3]) / 2
        if not (x0 <= cx <= x1 and y0 <= cy <= y1):
            continue
        for rc, b in boxes.items():
            if b[0] <= cx <= b[2] and b[1] <= cy <= b[3]:
                word_cells[k] = rc
                break
    vertical = sum(len(words[k]["text"]) for k in word_cells if round(words[k]["angle"] / 90) % 2 == 1)
    total = sum(len(words[k]["text"]) for k in word_cells) or 1
    t = Table(bbox=tuple(round(v, 2) for v in lt.bbox), cells=cells, header_levels=levels, header=header,
              column_roles=[column_role(h) for h in header], kind="UNKNOWN",
              rotation=90 if vertical / total > 0.5 else 0, confidence=0.9, span_ids=sorted(word_cells))
    t.word_cells, t.cell_boxes, t.cell_spans, t.source = word_cells, boxes, spans, "AZURE_DI"
    return t


def add_layout_tables(tables: list[Table], layout_tables: list, words: list[dict]) -> list[Table]:
    """Tablas del modelo de maquetación que hay que añadir a las de la rejilla. Una tabla de la rejilla con tipo
    reconocido manda (sus líneas son exactas): la de Azure que la pisa no entra. Las que caen en zonas sin tabla,
    o sobre una rejilla que no se supo identificar, sí."""
    def overlap(a, b) -> float:
        ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
        iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
        small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
        return ix * iy / small if small > 0 else 0.0

    out = []
    for lt in layout_tables:
        if any(t.kind != "UNKNOWN" and overlap(lt.bbox, t.bbox) >= 0.5 for t in tables):
            continue
        t = table_from_layout(lt, words)
        if t is not None:
            out.append(t)
    return out

"""Celdas de una tabla (tabla table_cells): estado del valor, número y unidad, y marca de su fila."""

from __future__ import annotations

import re

from .cabecera import _KINDS_RX, _norm, column_role
from .modelo import Table, covering

# ---------------------------------------------------------------- celdas (table_cells)

_HOLD_CELL = re.compile(r"\bHOLD\b")
_TBD_CELL = re.compile(r"\bTBD\b|\bT\.B\.D\b|\bTBA\b|\bTBC\b|TO BE (DEFINED|CONFIRMED)|POR DEFINIR|A DEFINIR")
_NA_CELL = re.compile(r"^\(?(N/?A|N\.A\.?|NO APLICA|NOT APPLICABLE|-{1,3}|—|–)\)?$")
_BARE_NUM = re.compile(r"^[+-]?\d+(?:[.,]\d+)?$")
_LEAD_NPS = re.compile(r"^(\d+(?:[.,]\d+)?(?:[ -]\d+/\d+)?|\d+/\d+)\s*(\"|”|'')")
_HEADER_UNIT = [(re.compile(r"KG/CM"), "kg/cm²"), (re.compile(r"\bKPA\b"), "kPa"), (re.compile(r"\bBARG?\b"), "bar"),
                (re.compile(r"\bMM\b"), "mm"), (re.compile(r"\bKG\b"), "kg"), (re.compile(r"[°º]|\bDEG|\bGRAD"), "°"),
                (re.compile(r"\bINCH|\bPULG|\(IN\)|\[IN\]|\(\"\)|\[\"\]"), '"'), (re.compile(r"\bLBS?\b"), "#")]


def _upper(s: str | None) -> str:
    """Mayúsculas y espacios simples, sin quitar símbolos (° y — cuentan en una celda; _norm los borra)."""
    return " ".join((s or "").upper().split())


def value_state(text: str) -> str:
    """VALUE · EMPTY · HOLD · TBD · NOT_APPLICABLE. Una casilla con HOLD no es una casilla vacía."""
    t = _upper(text)
    if not t:
        return "EMPTY"
    if _HOLD_CELL.search(t):
        return "HOLD"
    if _TBD_CELL.search(t):
        return "TBD"
    if _NA_CELL.match(t):
        return "NOT_APPLICABLE"
    return "VALUE"


def header_unit(header: str | None) -> str | None:
    """Unidad que declara la cabecera de una columna: ELEV. (mm) → mm, ORIENT. (°) → °, SIZE (INCH) → \"."""
    h = _upper(header)
    return next((u for rx, u in _HEADER_UNIT if rx.search(h)), None)


def cell_number(text: str, number_format: str | None) -> tuple[float | None, str | None]:
    """Número y unidad de una celda. Como en text_spans, con dos casos más propios de las tablas: un número suelto de
    una cifra también es un valor (2 es una cantidad, 0 una orientación) y un tamaño en pulgadas al principio vale
    aunque le siga más texto (12" [DN 300] → 12 \")."""
    from ..preprocesado.texto import numeric_and_unit, parse_number, token_kind  # textutil no depende de tables

    t = text.strip()
    if not t:
        return None, None
    kind = token_kind(t)
    if kind == "PLACEHOLDER":
        return None, None
    num, unit = numeric_and_unit(t, kind, number_format)
    if num is None and (m := _LEAD_NPS.match(t)):
        return numeric_and_unit(m.group(0), "NPS", number_format)
    if num is None and _BARE_NUM.match(t):
        num = parse_number(t, number_format)
    return num, unit


_MARK_TOKEN = re.compile(r"^[A-Z]{1,3}-?\d{1,3}[A-Z]?(?:[/-][A-Z]{0,3}\d{0,3}[A-Z]?)*$")
_POS_TOKEN = re.compile(r"^\d{1,4}[A-Z]?$")
_EDGES = re.compile(r"^[^0-9A-Za-z]+|[^0-9A-Za-z]+$")
MARK_KINDS = {"NOZZLE_SCHEDULE", "NOZZLE_LOADS", "TERMINAL_POINTS"}      # tablas cuya fila es una boquilla o conexión
_HEADER_WORDS = {"POS", "NO", "NR", "QTY", "TAG", "REF", "REV", "NA", "TYP",
                 "OF", "THE", "AND", "TO", "IN", "ON", "AT", "BY", "FOR", "DE", "LA", "EL", "EN", "DEL", "LOS"}
# Papeles cuyo valor es propio de cada boquilla: una fila que trae alguno no es la continuación de la de arriba
_OWN_VALUE_ROLES = {"MARK", "QTY", "SIZE", "OD", "RATING", "PROJECTION", "ORIENTATION", "ELEVATION", "X", "Y", "Z",
                    "FORCE", "MOMENT"}
_FRAME_ROLES = {"LINE_NO", "REVISION"}     # columnas del formulario, no de la tabla: no cuentan para continuar


def _continues(t: Table, ri: int, mark_col: int, cover: dict) -> bool:
    """¿La fila ri sigue a la de arriba? En las tablas de boquillas una descripción larga puede pasar a la línea de
    abajo del formulario sin marca propia. Es continuación si su casilla MARK está vacía, trae texto y todo su
    texto está en columnas de texto (servicio, notas, tipo…): ningún valor propio de una boquilla (cantidad,
    tamaño, rating, proyección, orientación, cota) ni aspecto de cabecera (una subtabla: Pos. · Qty. · Remarks)."""
    row = t.cells[ri]
    if (ri, mark_col) in cover or row[mark_col].strip():
        return False
    filled = [ci for ci, v in enumerate(row) if v.strip() and (ri, ci) not in cover
              and (ci >= len(t.column_roles) or t.column_roles[ci] not in _FRAME_ROLES)]
    if not filled:
        return False
    if any(ci < len(t.column_roles) and t.column_roles[ci] in _OWN_VALUE_ROLES for ci in filled):
        return False
    text = _norm(" ".join(row[ci] for ci in filled))
    # Rótulo de otra sección en la misma rejilla (DESIGN DATA, WEIGHTS). NOZZLE/CONNECTION no cuenta: es texto
    # normal de un servicio (UTILITY CONNECTION).
    if any(rx.search(text) for k, rx in _KINDS_RX if k != "NOZZLE_SCHEDULE"):
        return False
    return sum(1 for ci in filled if column_role(row[ci]) != "UNKNOWN") < 2


def row_mark(text: str) -> str | None:
    """Marca de una fila a partir de su celda MARK. Si la celda solo trae una palabra, es esa (sin la basura que el
    OCR deja en los bordes: «sv1/2|» → SV1/2). Si mezcla marca y descripción («781 PROCESS GAS 1ST STAGE INLET»)
    se queda con las marcas (N1, A3, MW1/2) o, si no hay, con los números de posición (781). Varias marcas en la
    misma celda se conservan («L7 L8 P1»). Un texto sin ninguna (una nota dentro de la tabla) no es una marca, y
    una palabra suelta tampoco si no lleva cifras y pasa de tres letras (NOZZLE, LOADS, MDMT) o es una palabra de
    cabecera (Pos., Qty., Nº de una subtabla dentro de la tabla)."""
    toks = [w for w in (_EDGES.sub("", w).upper() for w in text.split()) if w]
    if len(toks) == 1 and len(toks[0]) > 8 and not _MARK_TOKEN.match(toks[0]):
        return None             # un código largo (HDM-KX-C-0003, el nº de documento del pie) no es una marca
    if len(toks) <= 1:
        return toks[0] if toks and (any(ch.isdigit() for ch in toks[0]) or len(toks[0]) <= 3
                                    and toks[0] not in _HEADER_WORDS) else None
    found = [w for w in toks if _MARK_TOKEN.match(w)] or [w for w in toks if _POS_TOKEN.match(w)]
    return " ".join(found) or None


def cell_rows(t: Table, number_format: str | None) -> list[dict]:
    """Una fila por celda de la tabla, también las vacías, con las columnas de table_cells que salen de la
    detección (sin ids, documento ni span_ids, que pone el preprocesado). bbox_pt va como tupla (x0, y0, x1, y1).
    Una celda combinada es una sola fila, en su esquina de arriba a la izquierda, con row_span y col_span y la caja
    del grupo entero; las posiciones que tapa no se escriben.

    row_key es la marca de la fila (N1, K3B, L1-6), sacada de la columna MARK (que refine_roles deja solo en la
    columna que de verdad trae marcas), nunca el texto de la primera celda. Si la marca está en una celda combinada
    (N1 al lado de dos subfilas), row_key es el mismo en todas las filas que tapa; y en las tablas de boquillas una
    fila que continúa la de arriba sin marca propia (_continues) lleva el row_key de esa fila. Sin columna MARK,
    row_key es nulo."""
    marks = [ci for ci, role in enumerate(t.column_roles) if role == "MARK"]
    mark_col = marks[0] if marks else None
    units = [header_unit(h) for h in t.header]
    cover = covering(t.cell_spans)
    out = []
    prev_key = None
    for ri, row in enumerate(t.cells):
        is_header = ri < t.header_levels
        key = None
        if mark_col is not None and not is_header:
            mr, mc = cover.get((ri, mark_col), (ri, mark_col))
            if mr >= t.header_levels:
                key = row_mark(t.cells[mr][mc])
            if key is None and prev_key and t.kind in MARK_KINDS and _continues(t, ri, mark_col, cover):
                key = prev_key
        prev_key = key
        y0, y1 = t.row_bounds[ri] if ri < len(t.row_bounds) else (t.bbox[1], t.bbox[3])
        for ci, text in enumerate(row):
            if (ri, ci) in cover:
                continue
            x0, x1 = t.col_bounds[ci] if ci < len(t.col_bounds) else (t.bbox[0], t.bbox[2])
            if (ri, ci) in t.cell_boxes:
                x0, y0c, x1, y1c = t.cell_boxes[(ri, ci)]
            else:
                y0c, y1c = y0, y1
            rs, cs = t.cell_spans.get((ri, ci), (1, 1))
            state = value_state(text)
            num, unit = cell_number(text, number_format) if state == "VALUE" and not is_header else (None, None)
            out.append({
                "row_idx": ri, "col_idx": ci, "row_span": rs, "col_span": cs, "is_header": is_header,
                "header_text": (t.header[ci] or None) if ci < len(t.header) else None,
                "column_role": t.column_roles[ci] if ci < len(t.column_roles) else None,
                "row_key": key, "text": text, "value_state": state,
                "numeric_value": num, "unit_hint": unit or (units[ci] if num is not None and ci < len(units) else None),
                "bbox_pt": (round(x0, 2), round(y0c, 2), round(x1, 2), round(y1c, 2))})
    return out

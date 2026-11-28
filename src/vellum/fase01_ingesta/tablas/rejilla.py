"""Tablas dibujadas con líneas: rejillas de segmentos horizontales y verticales con texto en sus celdas.

El detector de PyMuPDF no encuentra las tablas de estos planos y en una hoja A0 tarda minutos, así que se usa uno
propio:
  1. segmentos alineados con los ejes (líneas, bordes de rectángulos y rectángulos rellenos muy finos), unidos;
  2. en los planos se aparta el marco de la hoja (líneas muy largas), pero se usa como borde si una tabla está pegada;
  3. grupos de segmentos que se cruzan → rejilla candidata;
  4. se acepta si tiene ≥ 2 filas y ≥ 2 columnas con texto y una proporción razonable de celdas llenas.
Las tablas pegadas como imagen no se leen aquí: quedan como regiones raster para OCR o visión."""

from __future__ import annotations

import bisect
import re

from .cabecera import column_role, header_levels
from .modelo import MIN_ROW_H, MIN_SEG, TOL, Seg, Table, covering
from .segmentos import extract_segments

# ---------------------------------------------------------------- rejillas

def _components(H: list[Seg], V: list[Seg]) -> list[tuple[list[Seg], list[Seg]]]:
    parent = list(range(len(H) + len(V)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    order = sorted(range(len(V)), key=lambda j: V[j].pos)
    xs = [V[j].pos for j in order]
    for i, h in enumerate(H):
        lo = bisect.bisect_left(xs, h.a - TOL)
        hi = bisect.bisect_right(xs, h.b + TOL)
        for k in range(lo, hi):
            j = order[k]
            v = V[j]
            if v.a - TOL <= h.pos <= v.b + TOL:
                ri, rj = find(i), find(len(H) + j)
                if ri != rj:
                    parent[ri] = rj
    groups: dict[int, tuple[list[Seg], list[Seg]]] = {}
    for i, h in enumerate(H):
        groups.setdefault(find(i), ([], []))[0].append(h)
    for j, v in enumerate(V):
        groups.setdefault(find(len(H) + j), ([], []))[1].append(v)
    return [g for g in groups.values() if len(g[0]) >= 2 and len(g[1]) >= 2]


def _cluster(values: list[float], gap: float) -> list[float]:
    out: list[float] = []
    for v in sorted(values):
        if out and v - out[-1] <= gap:
            continue
        out.append(v)
    return out


def _bounds(hs: list[Seg], vs: list[Seg]) -> tuple[float, float, float, float]:
    return (min([v.pos for v in vs] + [h.a for h in hs]), max([v.pos for v in vs] + [h.b for h in hs]),
            min([h.pos for h in hs] + [v.a for v in vs]), max([h.pos for h in hs] + [v.b for v in vs]))


def _xy_cut(hs: list[Seg], vs: list[Seg], depth: int = 0) -> list[tuple[list[Seg], list[Seg]]]:
    """Separa tablas pegadas que comparten bordes (y las secciones de un formulario de hoja de datos).

    Se corta donde cambia la estructura local: en x, si una línea vertical recorre casi todo el alto, ninguna línea
    horizontal local la cruza y hay líneas horizontales locales que terminan en ella por la izquierda y otras que
    empiezan por la derecha (dos tablas vecinas con filas distintas). Igual en y con las columnas. Las líneas
    globales (casi todo el ancho o alto: bordes, columna de nº de línea o de REV de una hoja de datos) no cuentan,
    y en una tabla normal no hay líneas locales que cambien, así que no se parte.
    """
    if depth > 12 or len(hs) < 2 or len(vs) < 2:
        return [(hs, vs)]
    xa, xb, ya, yb = _bounds(hs, vs)
    W, Hh = xb - xa, yb - ya

    inner_h = [h for h in hs if abs(h.pos - ya) > 3 and abs(h.pos - yb) > 3]
    inner_v = [v for v in vs if abs(v.pos - xa) > 3 and abs(v.pos - xb) > 3]
    local_h = [h for h in inner_h if h.length < 0.9 * W]
    local_v = [v for v in inner_v if v.length < 0.9 * Hh]

    # Un corte vale si hay líneas locales que terminan en él y otras que empiezan (dos tablas vecinas con filas o
    # columnas distintas) y casi ninguna lo cruza: se tolera una por cada ocho que terminan o empiezan, porque una
    # línea de una tabla que sigue colineal con otra de la tabla vecina se une al juntar segmentos y no debe
    # pegarlas (GAD_KX-C-0008_rev1). En una tabla normal las filas cruzan todos los separadores de columna.
    # Probado y descartado (26 nov): cortar también donde solo terminan o solo empiezan líneas, para separar tablas
    # con una franja de nota en medio, trocea los formularios de las hojas de datos (47 151 → 19 529 celdas).
    def cut_ok(lines: list[Seg], c: float) -> bool:
        ends = sum(1 for s in lines if abs(s.b - c) <= 3)
        starts = sum(1 for s in lines if abs(s.a - c) <= 3)
        crossing = sum(1 for s in lines if s.a < c - TOL and s.b > c + TOL)
        return ends > 0 and starts > 0 and crossing <= (ends + starts) // 8

    def vcut_ok(c: float) -> bool:
        return cut_ok(local_h, c)

    def hcut_ok(c: float) -> bool:
        return cut_ok(local_v, c)

    vcuts = _cluster([v.pos for v in inner_v if v.length >= 0.9 * Hh and vcut_ok(v.pos)], 2.0)
    if vcuts:
        edges = [xa] + vcuts + [xb]
        out = []
        for l, r in zip(edges, edges[1:]):
            hp = [Seg(h.pos, max(h.a, l), min(h.b, r)) for h in hs if h.b > l + TOL and h.a < r - TOL]
            hp = [h for h in hp if h.length >= MIN_SEG]
            vp = [v for v in vs if l - TOL <= v.pos <= r + TOL]
            out.extend(_xy_cut(hp, vp, depth + 1))
        return out
    hcuts = _cluster([h.pos for h in inner_h if h.length >= 0.9 * W and hcut_ok(h.pos)], MIN_ROW_H)
    if hcuts:
        edges = [ya] + hcuts + [yb]
        out = []
        for t, b in zip(edges, edges[1:]):
            vp = [Seg(v.pos, max(v.a, t), min(v.b, b)) for v in vs if v.b > t + TOL and v.a < b - TOL]
            vp = [v for v in vp if v.length >= MIN_SEG]
            hp = [h for h in hs if t - TOL <= h.pos <= b + TOL]
            out.extend(_xy_cut(hp, vp, depth + 1))
        return out
    return [(hs, vs)]


_NUMERIC_CELL = re.compile(r"^[+±-]?\d[\d.,]*(\s*(MM|°))?$", re.I)


def reading_order(keys: list, words: list[dict]) -> list:
    """Palabras de una celda en orden de lectura según el giro dominante del texto: a 90° (de abajo arriba) las líneas
    van de izquierda a derecha y cada línea de abajo arriba; a 270° al revés."""
    if not keys:
        return []
    weight = [0, 0, 0, 0]
    for k in keys:
        weight[int(round(words[k]["angle"] / 90.0)) % 4] += max(1, len(words[k]["text"]))
    q = max(range(4), key=lambda i: weight[i])

    def key(k):
        x0, y0, x1, y1 = words[k]["bbox"]
        return [(round(y0 / 3), x0), (round(x0 / 3), -y1), (-round(y1 / 3), -x1), (-round(x1 / 3), y0)][q]
    return sorted(keys, key=key)


def merged_groups(xs: list[float], ys: list[float], hs: list[Seg], vs: list[Seg]) -> list[tuple[int, int, int, int]]:
    """Celdas combinadas de una rejilla: grupos de casillas vecinas entre las que falta la línea que las separa.
    Devuelve rectángulos (fila0, fila1, columna0, columna1), inclusivos, en índices de la rejilla completa.

    Solo cuenta la falta de un separador que sí está dibujado en al menos la mitad de la tabla: una línea que solo
    existe en la cabecera no convierte cada fila de datos en una celda. Los grupos que no son rectángulos, o que
    se comen más de la mitad de la rejilla, se descartan (son rejillas a medio dibujar, no celdas combinadas)."""
    nr, nc = len(ys) - 1, len(xs) - 1
    if nr < 1 or nc < 1 or nr * nc < 2:
        return []

    def covered(segs: list[Seg], pos: float, tol: float, a: float, b: float) -> float:
        return sum(max(0.0, min(s.b, b) - max(s.a, a)) for s in segs if abs(s.pos - pos) <= tol)

    parent = list(range(nr * nc))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for j in range(1, nc):            # separador vertical entre las columnas j-1 y j
        if covered(vs, xs[j], 2.5, ys[0], ys[-1]) < 0.5 * (ys[-1] - ys[0]):
            continue
        for r in range(nr):
            if covered(vs, xs[j], 2.5, ys[r], ys[r + 1]) < 0.6 * (ys[r + 1] - ys[r]):
                parent[find(r * nc + j - 1)] = find(r * nc + j)
    for i in range(1, nr):            # separador horizontal entre las filas i-1 e i
        if covered(hs, ys[i], 3.0, xs[0], xs[-1]) < 0.5 * (xs[-1] - xs[0]):
            continue
        for c in range(nc):
            if covered(hs, ys[i], 3.0, xs[c], xs[c + 1]) < 0.6 * (xs[c + 1] - xs[c]):
                parent[find((i - 1) * nc + c)] = find(i * nc + c)
    groups: dict[int, list[int]] = {}
    for k in range(nr * nc):
        groups.setdefault(find(k), []).append(k)
    out = []
    for members in groups.values():
        if len(members) < 2 or len(members) > 0.5 * nr * nc:
            continue
        rows, cols = [k // nc for k in members], [k % nc for k in members]
        r0, r1, c0, c1 = min(rows), max(rows), min(cols), max(cols)
        if (r1 - r0 + 1) * (c1 - c0 + 1) == len(members):
            out.append((r0, r1, c0, c1))
    return out


def one_text(group: tuple[int, int, int, int], grid: dict, words: list[dict], xs: list[float], ys: list[float]) -> bool:
    """¿El texto de un grupo de casillas sin separador es un solo texto? Sí si está en una única casilla, o si pasa
    de una a otra sin cortarse: una palabra pisa la línea que falta, o la frase sigue en la casilla de al lado con
    un espacio normal. Tres marcas en tres filas a las que les falta la línea (N2, N3, N4) son tres celdas."""
    r0, r1, c0, c1 = group
    filled = [(r, c) for r in range(r0, r1 + 1) for c in range(c0, c1 + 1) if grid.get((r, c))]
    if len(filled) <= 1:
        return True
    parent = {rc: rc for rc in filled}

    def find(rc):
        while parent[rc] != rc:
            rc = parent[rc]
        return rc

    def boxes(rc):
        return [words[k]["bbox"] for k in grid[rc]]

    for r, c in filled:
        right, below = (r, c + 1), (r + 1, c)
        if right in parent:
            x = xs[c + 1]
            a, b = boxes((r, c)), boxes(right)
            crosses = any(w[0] < x - 1 and w[2] > x + 1 for w in a + b)
            runs_on = any(min(p[3], q[3]) - max(p[1], q[1]) >= 0.5 * min(p[3] - p[1], q[3] - q[1])
                          and q[0] - p[2] <= 0.8 * min(p[3] - p[1], q[3] - q[1]) for p in a for q in b)
            if crosses or runs_on:
                parent[find((r, c))] = find(right)
        if below in parent:
            y = ys[r + 1]
            if any(w[1] < y - 1 and w[3] > y + 1 for w in boxes((r, c)) + boxes(below)):
                parent[find((r, c))] = find(below)
    return len({find(rc) for rc in filled}) == 1


def header_with_parents(cells: list[list[str]], levels: int, spans: dict) -> list[str]:
    """Cabecera de cada columna con los niveles unidos. Una celda de cabecera combinada vale para todas las columnas
    que tapa (LISTA DE TUBULADURAS encima de RATING y SCH.), salvo que tape la tabla entera: eso es un título."""
    cover = covering(spans)
    ncols = len(cells[0]) if cells else 0
    out = []
    for j in range(ncols):
        parts, seen = [], set()
        for i in range(levels):
            a = cover.get((i, j), (i, j))
            if a in seen or (a in spans and spans[a][1] >= ncols):
                continue
            seen.add(a)
            if cells[a[0]][a[1]]:
                parts.append(cells[a[0]][a[1]])
        out.append(" / ".join(parts))
    return out




def _row_groups(hs: list[Seg], vs: list[Seg], ys: list[float]) -> list[tuple[list[Seg], list[Seg]]]:
    """Filas de un bloque agrupadas por las columnas que comparten: dos filas seguidas van juntas si alguna línea
    vertical interior las cruza a las dos. Una fila sin verticales interiores (un rótulo de todo el ancho) corta.
    Solo devuelve algo si sale más de un grupo de al menos dos filas."""
    x0, x1 = min(h.a for h in hs), max(h.b for h in hs)

    def inner(r: int) -> list[float]:
        a, b = ys[r], ys[r + 1]
        return [v.pos for v in vs if x0 + 2 < v.pos < x1 - 2 and v.a <= a + TOL and v.b >= b - TOL]

    groups: list[list[int]] = []
    cur: list[int] = []
    prev: list[float] = []
    for r in range(len(ys) - 1):
        here = inner(r)
        if not here or (cur and not any(abs(p - q) <= 2.0 for p in here for q in prev)):
            if cur:
                groups.append(cur)
            cur = []
        if here:
            cur.append(r)
        prev = here
    if cur:
        groups.append(cur)
    out = []
    for g in (g for g in groups if len(g) >= 2):
        ya, yb = ys[g[0]], ys[g[-1] + 1]
        sh = [h for h in hs if ya - TOL <= h.pos <= yb + TOL]
        sv = [Seg(v.pos, max(v.a, ya), min(v.b, yb)) for v in vs if v.a < yb - TOL and v.b > ya + TOL]
        if len(sh) >= 2 and len(sv) >= 2:
            out.append((sh, sv))
    return out if len(out) > 1 else []


def detect_tables(drawings: list[dict], words: list[dict], page_w: float, page_h: float,
                  is_drawing: bool) -> list[Table]:
    """words: palabras visibles, dicts con 'text', 'bbox', 'angle'. Las celdas se llenan palabra a palabra, porque
    hay PDF que escriben una fila entera en un solo fragmento. Devuelve las tablas aceptadas; `span_ids` son los
    índices de las palabras usadas y `word_cells` su celda (fila, columna)."""
    H, V = extract_segments(drawings)
    frame_h: list[Seg] = []
    frame_v: list[Seg] = []
    if is_drawing:
        # Marco de la hoja y separadores largos (columna de tablas, franja inferior): se apartan para que no unan
        # todas las tablas con el dibujo; luego se usan como borde de la tabla que tengan al lado.
        frame_h = [s for s in H if s.length >= 0.7 * page_w]
        frame_v = [s for s in V if s.length >= 0.7 * page_h]
        H = [s for s in H if s.length < 0.7 * page_w]
        V = [s for s in V if s.length < 0.7 * page_h]
    centers = [((w["bbox"][0] + w["bbox"][2]) / 2, (w["bbox"][1] + w["bbox"][3]) / 2) for w in words]
    blocks = [b for hs, vs in _components(H, V) for b in _xy_cut(hs, vs) if len(b[0]) >= 2 and len(b[1]) >= 2]

    def block_area(i: int) -> float:
        ax0, ax1, ay0, ay1 = _bounds(*blocks[i])
        return (ax1 - ax0) * (ay1 - ay0)

    # Hay rejillas dentro de otras (formularios API 650: un bloque grande con tablas dentro). Cada palabra es de
    # una sola tabla, la más pequeña que la contiene: los bloques se evalúan de menor a mayor y una palabra ya
    # usada no vuelve a contar. El orden de salida sigue siendo el de los bloques, para no mover los ids.
    found: dict[int, Table] = {}
    taken: set[int] = set()
    order = sorted(range(len(blocks)), key=block_area)
    parts: set[int] = set()          # bloques que salen de partir uno rechazado (no se vuelven a partir)
    pos = 0
    while pos < len(order):
        bi = order[pos]
        pos += 1
        hs, vs = blocks[bi]
        x0, x1, y0, y1 = _bounds(hs, vs)
        if (x1 - x0) < 30 or (y1 - y0) < 12:
            continue
        if is_drawing and (x1 - x0) * (y1 - y0) > 0.85 * page_w * page_h:
            continue
        xs_lines = [v.pos for v in vs]
        ys_lines = [h.pos for h in hs]
        # Bordes perdidos al apartar el marco: la línea larga más cercana que cierra la tabla por cada lado.
        for side, cands in (("l", [f.pos for f in frame_v if f.a - TOL <= y0 and f.b + TOL >= y1 and x0 - 80 < f.pos < x0]),
                            ("r", [f.pos for f in frame_v if f.a - TOL <= y0 and f.b + TOL >= y1 and x1 < f.pos < x1 + 80]),
                            ("t", [f.pos for f in frame_h if f.a - TOL <= x0 and f.b + TOL >= x1 and y0 - 80 < f.pos < y0]),
                            ("b", [f.pos for f in frame_h if f.a - TOL <= x0 and f.b + TOL >= x1 and y1 < f.pos < y1 + 80])):
            if cands:
                (xs_lines if side in "lr" else ys_lines).append(max(cands) if side in "lt" else min(cands))
        xs = _cluster(xs_lines + [x0, x1], 2.0)
        ys = _cluster(ys_lines + [y0, y1], MIN_ROW_H - 0.5)
        if len(xs) < 3 or len(ys) < 3:
            continue
        bx0, bx1, by0, by1 = xs[0], xs[-1], ys[0], ys[-1]
        grid: dict[tuple[int, int], list[int]] = {}
        for k, (cx, cy) in enumerate(centers):
            if bx0 < cx < bx1 and by0 < cy < by1:
                grid.setdefault((bisect.bisect_right(ys, cy) - 1, bisect.bisect_right(xs, cx) - 1), []).append(k)
        if len(grid) < 4:
            continue
        rows_used = sorted({r for r, _ in grid})
        cols_used = sorted({c for _, c in grid})
        if len(rows_used) < 2 or len(cols_used) < 2:
            continue
        fill = len(grid) / (len(rows_used) * len(cols_used))
        multi = sum(1 for r in rows_used if sum(1 for c in cols_used if (r, c) in grid) >= 2) / len(rows_used)
        long_rows = sum(1 for h in hs if h.length >= 0.6 * (bx1 - bx0))
        regularity = min(1.0, long_rows / max(2, len(rows_used)))
        # Si es una rejilla o no se decide con todas sus palabras (arriba); sus filas, columnas y celdas salen solo
        # de las que no son ya de una tabla más pequeña de dentro.
        grid = {rc: left for rc, ks in grid.items() if (left := [k for k in ks if k not in taken])}
        rows_used = sorted({r for r, _ in grid})
        cols_used = sorted({c for _, c in grid})
        if len(rows_used) < 2 or len(cols_used) < 2:
            continue
        cells, word_ids, word_cells = [], [], {}
        for ri, r in enumerate(rows_used):
            row = []
            for ci, c in enumerate(cols_used):
                ks = reading_order(grid.get((r, c), []), words)
                row.append(" ".join(words[k]["text"] for k in ks).strip())
                for k in ks:
                    word_cells[k] = (ri, ci)
                word_ids.extend(ks)
            cells.append(row)
        # Celdas combinadas: el texto entero va a la esquina de arriba a la izquierda, con la caja de todo el grupo.
        spans: dict[tuple[int, int], tuple[int, int]] = {}
        boxes: dict[tuple[int, int], tuple] = {}
        levels_split = header_levels(cells)      # con el rótulo de un grupo aún repartido en sus casillas
        for r0, r1, c0, c1 in merged_groups(xs, ys, hs, vs):
            ks = [k for r in range(r0, r1 + 1) for c in range(c0, c1 + 1) for k in grid.get((r, c), [])]
            if not ks or not one_text((r0, r1, c0, c1), grid, words, xs, ys):
                continue
            rr = [ri for ri, r in enumerate(rows_used) if r0 <= r <= r1]
            cc = [ci for ci, c in enumerate(cols_used) if c0 <= c <= c1]
            anchor = (rr[0], cc[0])
            for ri in rr:
                for ci in cc:
                    cells[ri][ci] = ""
            ks = reading_order(ks, words)
            cells[anchor[0]][anchor[1]] = " ".join(words[k]["text"] for k in ks).strip()
            for k in ks:
                word_cells[k] = anchor
            boxes[anchor] = (xs[c0], ys[r0], xs[c1 + 1], ys[r1 + 1])
            if len(rr) * len(cc) > 1:
                spans[anchor] = (len(rr), len(cc))
        filled = [c for row in cells for c in row if c]
        if len(filled) < 4:        # todo su texto era de las tablas de dentro: no es una tabla, es su marco
            continue
        numeric = sum(1 for c in filled if _NUMERIC_CELL.match(c)) / max(1, len(filled))
        # Un rótulo de tres palabras unido en una celda pesa menos al contar cabeceras: vale el mayor de los dos
        # recuentos. Y una celda de cabecera que ocupa varias filas (NOZZLE MARK al lado de SIZE / RATING) las hace
        # todas de cabecera.
        levels = max(levels_split, header_levels(cells))
        for (ar, _), (rs, _) in spans.items():
            if ar < levels < ar + rs <= min(3, len(cells) - 1):
                levels = ar + rs
        titles = [cells[ar][ac] for (ar, ac), (_, cs) in sorted(spans.items()) if ar < levels and cs >= len(cols_used)]
        own = [" / ".join(cells[i][j] for i in range(levels) if cells[i][j] and spans.get((i, j), (1, 1))[1] < len(cols_used))
               for j in range(len(cols_used))]
        header = header_with_parents(cells, levels, spans)
        # El papel sale primero del nivel más bajo de la cabecera (SIZE debajo de NOZZLE DATA es SIZE, no MARK),
        # luego de la cabecera propia de la columna y solo al final de la del grupo que la tapa.
        leaf = [cells[levels - 1][j] if levels else "" for j in range(len(cols_used))]
        roles = [next((r for r in map(column_role, (lf, o, h)) if r != "UNKNOWN"), "UNKNOWN")
                 for lf, o, h in zip(leaf, own, header)]
        known_roles = sum(1 for r in roles if r != "UNKNOWN")
        # Rejillas del dibujo (cotas, detalles) que no son tablas: pocas celdas llenas, filas de una sola celda,
        # casi todo números sueltos y ninguna cabecera reconocible.
        # En las hojas de datos muchas casillas están vacías por diseño: se exige menos relleno.
        if (fill < 0.25 or multi < 0.5) if is_drawing else (fill < 0.1 or multi < 0.3):
            # Dos tablas apiladas sin hueco que el corte no separa (GAD_KW-C-0001_rev2: lista de documentos de
            # una celda por fila encima de las cargas en la base) se rechazan juntas por poco relleno. Se prueban
            # por separado los grupos de filas que comparten columnas; ids nuevos al final, sin mover los demás.
            if is_drawing and bi not in parts:
                for sub in _row_groups(hs, vs, ys):
                    blocks.append(sub)
                    parts.add(len(blocks) - 1)
                    order.insert(pos, len(blocks) - 1)
            continue
        if is_drawing and known_roles == 0 and (numeric > 0.6 or regularity < 0.3
                                                or len(rows_used) * len(cols_used) < 20):
            continue
        # Una franja de tablas pegadas que no se ha sabido separar (la de abajo de GAD_KX-C-0001: datos de diseño,
        # cargas, pesos, materiales y boquillas, 74 × 62) no es una tabla: más de 30 columnas casi sin cabecera.
        if is_drawing and len(cols_used) > 30 and known_roles < 0.2 * len(cols_used):
            continue
        vertical = sum(len(words[k]["text"]) for k in word_ids if round(words[k]["angle"] / 90) % 2 == 1)
        total = sum(len(words[k]["text"]) for k in word_ids) or 1
        conf = 0.45 + 0.25 * min(1.0, fill / 0.6) + 0.15 * regularity + 0.1 * min(1.0, known_roles / 3)
        t = Table(bbox=(round(bx0, 2), round(by0, 2), round(bx1, 2), round(by1, 2)), cells=cells, header_levels=levels,
                  header=header, column_roles=roles, kind="UNKNOWN", rotation=90 if vertical / total > 0.5 else 0,
                  confidence=round(min(0.95, conf), 2), span_ids=word_ids)
        t.word_cells, t.cell_spans, t.cell_boxes = word_cells, spans, boxes
        t.inner_title = " ".join(titles) or None
        # Las líneas de la rejilla que limitan cada fila y columna con texto: dan el bbox de cada celda.
        t.row_bounds = [(ys[r], ys[r + 1]) for r in rows_used]
        t.col_bounds = [(xs[c], xs[c + 1]) for c in cols_used]
        found[bi] = t
        taken.update(word_ids)
    return [found[bi] for bi in sorted(found)]

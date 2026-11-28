"""Segmentos alineados con los ejes sacados de los dibujos vectoriales de la página, ya unidos."""

from __future__ import annotations

from .modelo import MIN_SEG, Seg

# ---------------------------------------------------------------- segmentos

def extract_segments(drawings: list[dict]) -> tuple[list[Seg], list[Seg]]:
    H: list[Seg] = []
    V: list[Seg] = []

    def add_rect(x0, y0, x1, y1, edges: bool):
        w, h = x1 - x0, y1 - y0
        if w < 2.0 and h >= MIN_SEG:
            V.append(Seg((x0 + x1) / 2, y0, y1))
        elif h < 2.0 and w >= MIN_SEG:
            H.append(Seg((y0 + y1) / 2, x0, x1))
        elif edges and w >= MIN_SEG and h >= MIN_SEG:
            H.extend([Seg(y0, x0, x1), Seg(y1, x0, x1)])
            V.extend([Seg(x0, y0, y1), Seg(x1, y0, y1)])

    for d in drawings:
        r = d["rect"]
        if d.get("fill") is not None and (r.width < 2.0 or r.height < 2.0):
            add_rect(r.x0, r.y0, r.x1, r.y1, False)
            continue
        for it in d["items"]:
            kind = it[0]
            if kind == "l":
                p, q = it[1], it[2]
                if abs(p.y - q.y) < 0.6 and abs(p.x - q.x) >= MIN_SEG:
                    H.append(Seg((p.y + q.y) / 2, min(p.x, q.x), max(p.x, q.x)))
                elif abs(p.x - q.x) < 0.6 and abs(p.y - q.y) >= MIN_SEG:
                    V.append(Seg((p.x + q.x) / 2, min(p.y, q.y), max(p.y, q.y)))
            elif kind == "re":
                rr = it[1]
                add_rect(rr.x0, rr.y0, rr.x1, rr.y1, True)
            elif kind == "qu":
                q = it[1]
                xs = [q.ul.x, q.ur.x, q.ll.x, q.lr.x]
                ys = [q.ul.y, q.ur.y, q.ll.y, q.lr.y]
                if abs(q.ul.y - q.ur.y) < 0.6 and abs(q.ul.x - q.ll.x) < 0.6:
                    add_rect(min(xs), min(ys), max(xs), max(ys), True)
    return _merge(H), _merge(V)


def _merge(segs: list[Seg]) -> list[Seg]:
    """Une segmentos colineales que se solapan o casi se tocan.

    Primero se agrupan por posición (a ≤ 0,75 pt del primero del grupo) y dentro de cada grupo se unen los tramos
    por orden de inicio. Antes se ordenaba por posición redondeada y cada segmento se comparaba solo con el último:
    un trazo corto de otra zona de la hoja (y=1434,96, x 2281–2323) se tragaba la línea de tabla que venía detrás
    (y=1435,68, x 71–990) y dos filas de la tabla de boquillas quedaban en una (L7 L8 P1 en GAD_KX-C-0003_rev2)."""
    out: list[Seg] = []
    ordered = sorted(segs, key=lambda s: s.pos)
    i = 0
    while i < len(ordered):
        j = i
        while j < len(ordered) and ordered[j].pos - ordered[i].pos <= 0.75:
            j += 1
        run: list[Seg] = []
        for s in sorted(ordered[i:j], key=lambda s: s.a):
            if run and s.a <= run[-1].b + 1.5:
                run[-1].b = max(run[-1].b, s.b)
            else:
                run.append(Seg(s.pos, s.a, s.b))
        out.extend(run)
        i = j
    return [s for s in out if s.length >= MIN_SEG]

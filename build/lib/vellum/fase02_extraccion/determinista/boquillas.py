"""Boquillas: tablas de boquillas (con rejilla o de texto alineado sin líneas) y, sin tabla, marcas del dibujo junto a cotas.

Parte de ``vellum.fase02_extraccion.determinista`` (viene de ``extract/deterministic.py``)."""
from __future__ import annotations

import math
import re

from vellum.core.contrato import unidades as U
from vellum.fase02_extraccion.evidencia import Evidence
from .vocabulario import HEADER_ROLES, HOLD_RE, VOCAB
from .texto import expand_marks, FACING, FLANGE, MARK_RE, number, parse_rating, parse_size
from .pagina import center, px, set_scale
from .lecturas import Readings
from .cotas import is_elevation


# Tipos de detected_tables de los que se leen boquillas (table_kind_guess); nulo = tabla sin clasificar.
NOZZLE_TABLE_KINDS = (None, "UNKNOWN", "NOZZLE_SCHEDULE")


# ------------------------------------------------------------------ boquillas (tablas)
def _nozzle_tables(R: Readings, ev: Evidence, roles) -> set[str]:
    marks: set[str] = set()
    deleted: set[str] = set()          # anuladas en el GA: no existen en esta revisión, tampoco en la hoja de datos
    for doc_id, role in roles:
        for t in ev.tables_of(doc_id):
            cr = t.get("column_roles") or []
            # Solo tablas de boquillas o sin tipo. Una lista de materiales o de pesos también tiene columna de marca
            # (Pos. / Item) y de designación, pero sus filas son chapas y piezas (V05 · ESP. 18 x 3050 x 13094).
            if t.get("table_kind_guess") not in NOZZLE_TABLE_KINDS or "MARK" not in cr:
                continue
            if not {"SERVICE", "TYPE", "FACING", "QTY", "SIZE", "X"} & set(cr):
                continue
            col: dict[str, int] = {}
            for j, r in enumerate(cr):
                col.setdefault(r, j)
            rows, skipped = 0, []
            hdr = " ".join(str(h) for h in (t.get("header") or [])).upper()
            accessories = False
            for i, row in enumerate(t.get("cells") or []):
                vals = {r: (row[j] or "") for r, j in col.items() if j < len(row)}
                line = " ".join(str(c or "") for c in row)
                mark_txt = vals.get("MARK", "")
                if VOCAB["deleted"] is not None and VOCAB["deleted"].search(mark_txt):
                    # «N5 (deleted)»: la marca sin el paréntesis; la boquilla no existe en esta revisión
                    gone = expand_marks(re.sub(r"[(\[].*?[)\]]|" + VOCAB["deleted"].pattern, " ", mark_txt, flags=re.I))
                    if role == "GA":
                        deleted.update(gone)
                    continue
                if not expand_marks(mark_txt):
                    # una fila sin marca puede abrir una sección: accesorios (no son boquillas) o boquillas otra vez
                    if VOCAB["section_accessories"] is not None and VOCAB["section_accessories"].search(line):
                        accessories = True
                    elif VOCAB["section_nozzles"] is not None and VOCAB["section_nozzles"].search(line):
                        accessories = False
                    continue
                if accessories:
                    skipped.append(vals.get("MARK", "").strip())
                    continue
                ms = _row_marks(vals, i, {r: {"cell": (t, i, j)} for r, j in col.items()}, R, marks, hdr)
                rows += bool(ms)
            if rows:
                R.trace.append(f"tabla {t['table_id']} ({role}, {t.get('method')}): {rows} filas de boquillas")
            if skipped:
                R.trace.append(f"tabla {t['table_id']} ({role}): {len(skipped)} filas de accesorios, no son boquillas "
                               f"({', '.join(skipped[:8])})")
        if not any(t.get("column_roles") and "MARK" in t["column_roles"] for t in ev.tables_of(doc_id)):
            _text_tables(R, ev, doc_id, role, marks)
    if deleted:
        # El GA manda: una boquilla anulada en esta revisión no existe aunque otro documento (la hoja de datos, más
        # antigua) aún la liste
        R.items[:] = [r for r in R.items if not (r["entity"] == "NOZZLE" and r["key"] in deleted)]
        marks -= deleted
        R.trace.append(f"boquillas anuladas en el GA: {', '.join(sorted(deleted))}")
    return marks


def _row_marks(vals: dict[str, str], i: int, cite: dict[str, dict], R: Readings, marks: set[str], hdr: str) -> list[str]:
    """Lecturas de una fila de tabla de boquillas. vals: papel de columna → texto; cite: papel → cita (cell o span)."""
    get = lambda r: vals.get(r, "") or ""  # noqa: E731
    ms = expand_marks(get("MARK"))
    if not ms:
        return []
    size_src = "SIZE" if get("SIZE").strip() else ("QTY" if '"' in get("QTY") else "SERVICE")
    size, unit, _ = parse_size(get(size_src))
    size_note = None
    if size is None and size_src == "SIZE" and re.fullmatch(r"\s*\d+(?:[.,]\d+|\s+\d/\d)?\s*", get("SIZE")):
        size = U.parse_number(get("SIZE").strip(), prefer="decimal")
        unit = "DN" if "DN" in hdr and size > 60 else "in"
        size_note = f"unidad deducida de la cabecera de la tabla ({unit})"
    rating = parse_rating(get("RATING"))
    na = VOCAB["not_applicable"]
    size_na = na is not None and bool(na.match(get("SIZE")))
    rating_na = na is not None and (bool(na.match(get("RATING"))) or (size_na and not get("RATING").strip(" -")))
    typ = f"{get('TYPE')} {get('FACING')}".upper()
    facing = next((f for f, p in FACING if re.search(p, typ)), None) or (
        "RF" if re.search(r"RF\b", get("TYPE").upper()) else None)
    ftype = next((f for f, p in FLANGE if re.search(p, typ)), None) or (
        "LWN" if get("TYPE").upper().startswith("LWN") else "WN" if get("TYPE").upper().startswith("WN") else None)
    c = lambda r: cite.get(r, {})  # noqa: E731
    for m in ms:
        marks.add(m)
        R.add("NOZZLE", m, "mark", text=m, conf=0.95, **c("MARK"))
        if size is not None and size_src in cite:
            R.add("NOZZLE", m, "size", value=size, unit=unit, raw=get(size_src), conf=0.9 if not size_note else 0.8,
                  note=size_note, **c(size_src))
        elif size_na and "SIZE" in cite:
            R.add("NOZZLE", m, "size", state="NOT_APPLICABLE", conf=0.8, note=f"la tabla dice «{get('SIZE').strip()}»",
                  **c("SIZE"))
        if rating is not None:
            R.add("NOZZLE", m, "rating", value=rating, unit="#", conf=0.9, **c("RATING"))
        elif rating_na and ("RATING" in cite or "SIZE" in cite):
            R.add("NOZZLE", m, "rating", state="NOT_APPLICABLE", conf=0.8,
                  note="sin brida: la tabla dice «NA»", **c("RATING" if "RATING" in cite else "SIZE"))
        elif "RATING" in cite and get("RATING").strip(" -") == "" and "cell" in cite["RATING"]:
            R.add("NOZZLE", m, "rating", state="NOT_APPLICABLE", conf=0.7, **c("RATING"))
        if facing:
            R.add("NOZZLE", m, "facing", text=facing, conf=0.9, **c("FACING" if get("FACING") else "TYPE"))
        if ftype:
            R.add("NOZZLE", m, "flange_type", text=ftype, conf=0.9, **c("TYPE"))
        if get("SCHEDULE").strip(" -"):
            R.add("NOZZLE", m, "schedule", text=get("SCHEDULE").strip(), conf=0.85, **c("SCHEDULE"))
        if get("SERVICE").strip(" -"):
            R.add("NOZZLE", m, "service", text=get("SERVICE").strip(), conf=0.9, **c("SERVICE"))
        pj = get("PROJECTION")
        if re.fullmatch(r"\s*\d[\d.,]*\s*(mm)?\s*", pj):
            R.add("NOZZLE", m, "projection", value=number(pj), unit="mm", conf=0.85, **c("PROJECTION"))
        elif pj and (HOLD_RE.search(pj) or re.search(r"SEE DWG|SEE DRAWING|VER PLANO", pj, re.I)):
            R.add("NOZZLE", m, "projection", state="HOLD" if HOLD_RE.search(pj) else "NOT_OBSERVED", conf=0.7,
                  note=f"la tabla dice «{pj.strip()}»", **c("PROJECTION"))
        for role_, fld, unit_ in (("ELEVATION", "elevation", "mm"), ("ORIENTATION", "orientation", "deg"),
                                  ("X", "position_x", "mm"), ("Y", "position_y", "mm"), ("Z", "position_z", "mm")):
            v = number(get(role_))
            if v is not None and re.fullmatch(r"\s*[-+]?\d[\d.,]*\s*[°º]?\s*", get(role_)):
                R.add("NOZZLE", m, fld, value=v, unit=unit_, conf=0.85, **c(role_))
    return ms


def header_role(text: str) -> str | None:
    """Papel de una celda de cabecera: la celda entera o, si no, su primera palabra («height over» → ELEVATION,
    «height (local)» → ELEVATION). Así valen las cabeceras de varias palabras sin listarlas una a una."""
    t = text.strip()
    for cand in (t, t.split()[0] if t.split() else ""):
        for r, p in HEADER_ROLES:
            if cand and p.match(cand):
                return r
    return None


def _text_tables(R: Readings, ev: Evidence, doc_id: str, role: str, marks: set[str]) -> None:
    """Tablas de boquillas dibujadas sin líneas (texto alineado; el detector de rejillas no las ve, p. ej. KX-C-0001)."""
    for page in ev.pages_of(doc_id):
        set_scale(page)
        spans = ev.spans_of(page["page_id"])
        for h in spans:
            if not dict(HEADER_ROLES)["MARK"].match(h["text"].strip()):
                continue
            hx, hy = h["bbox_pt"]["x0"], center(h["bbox_pt"])[1]
            band = [s for s in spans if abs(center(s["bbox_pt"])[1] - hy) < px(12) and 0 <= s["bbox_pt"]["x0"] - hx < px(800)]
            cols: dict[str, float] = {}
            for s in sorted(band, key=lambda s: s["bbox_pt"]["x0"]):
                r = header_role(s["text"])
                if r and r not in cols:
                    cols[r] = s["bbox_pt"]["x0"]
            if len(cols) < 4 or "SIZE" not in cols and "RATING" not in cols:
                continue
            xs = sorted(cols.items(), key=lambda kv: kv[1])
            y, n, last = hy + 8, 0, hy
            body = sorted((s for s in spans if center(s["bbox_pt"])[1] > hy + px(6) and abs(s["bbox_pt"]["x0"] - hx) < px(20)
                           and expand_marks(s["text"])), key=lambda s: center(s["bbox_pt"])[1])
            for ms in body:
                cy = center(ms["bbox_pt"])[1]
                if cy - last > px(45):
                    break
                last = cy
                row = [s for s in spans if abs(center(s["bbox_pt"])[1] - cy) < px(3) and hx - px(10) <= s["bbox_pt"]["x0"] < xs[-1][1] + px(250)]
                vals, cite, dist = {}, {}, {}
                for s in row:
                    r, x = min(xs, key=lambda kv: abs(kv[1] - s["bbox_pt"]["x0"]))
                    d = abs(x - s["bbox_pt"]["x0"])
                    if d < dist.get(r, float("inf")):          # en cada columna, el valor más cercano a su cabecera
                        vals[r], cite[r], dist[r] = s["text"], {"span": s}, d
                vals["MARK"], cite["MARK"] = ms["text"], {"span": ms}
                n += bool(_row_marks(vals, 0, cite, R, marks, " ".join(cols)))
            if n:
                R.trace.append(f"tabla de texto sin líneas ({role} p{page['page_no']}): {n} filas de boquillas")
                return


def _drawing_marks(R: Readings, ev: Evidence) -> set[str]:
    """Sin tabla de boquillas (KX-C-0001): marcas del GA que están junto a una cota «EL.» (una lectura por marca)."""
    marks: set[str] = set()
    for page in ev.pages_of(ev.job["ga_doc_id"]):
        set_scale(page)
        spans = ev.spans_of(page["page_id"])
        els = [center(s["bbox_pt"]) for s in spans if is_elevation(s["text"])]
        for s in spans:
            if s.get("token_kind") != "NOZZLE_MARK" and not MARK_RE.match(s["text"].strip()):
                continue
            c = center(s["bbox_pt"])
            if not any(math.dist(c, e) < px(90) for e in els):   # vale también en vistas giradas
                continue
            for m in expand_marks(s["text"]):
                if m not in marks:
                    marks.add(m)
                    R.add("NOZZLE", m, "mark", text=m, span=s, conf=0.6,
                          note="marca del dibujo (el GA no tiene tabla de boquillas legible)")
    if marks:
        R.trace.append(f"sin tabla de boquillas: {len(marks)} marcas del dibujo junto a cotas")
    return marks

"""Lo que lee la clasificación del almacén: la evidencia de cada documento (páginas, texto, tablas y títulos de zona),
los equipos ya clasificados y los perfiles de procesado.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone

from .modelo import DocEvidence, Line

DOC_COLS = ["doc_id", "tag", "file_name", "file_ext", "doc_type_hint", "naming_pattern", "source_folder", "page_count",
            "text_quality", "languages", "number_format", "rev", "is_latest", "ingest_status", "data_alert"]
EQUIPMENT_COLS = ["equipment_id", "tag", "family", "equipment_class", "support_type", "unit_system", "design_code",
                  "flange_standard", "profile_id", "labels_confidence", "signals_agree", "classification_status",
                  "label_version", "reroute_reason", "classified_by", "classified_at", "created_at", "review_reason"]


def _j(v):
    if v is None or isinstance(v, (list, dict)):
        return v
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return v


def _bbox(v) -> tuple | None:
    v = _j(v)
    if isinstance(v, dict) and v.get("x0") is not None:
        return (float(v["x0"]), float(v["y0"]), float(v["x1"]), float(v["y1"]))
    return None


def _bool(v) -> bool | None:
    if v is None:
        return None
    return v if isinstance(v, bool) else str(v).lower() == "true"


def load_evidence(db, tags: list[str] | None, preproc_version: str) -> dict[str, list[DocEvidence]]:
    """Documentos con TAG ya preprocesados (o que no son PDF) y su evidencia, agrupados por TAG en mayúsculas."""
    wanted = {t.upper() for t in tags} if tags else None
    docs = [d for d in db.leer("documents", DOC_COLS, en={"ingest_status": ["PREPROCESSED", "UPLOADED"]})
            if d["tag"] and (wanted is None or d["tag"].upper() in wanted)]
    # Un PDF sin preprocesar no aporta evidencia todavía; un fichero que no es PDF (IFC) solo se etiqueta por el nombre
    docs = [d for d in docs if d["file_ext"] != "pdf" or d["ingest_status"] == "PREPROCESSED"]
    by_doc: dict[str, DocEvidence] = {}
    for d in docs:
        d["languages"] = _j(d["languages"])
        d["rev"] = int(d["rev"]) if d["rev"] is not None else None
        d["page_count"] = int(d["page_count"]) if d["page_count"] is not None else None
        d["is_latest"] = _bool(d["is_latest"])
        by_doc[d["doc_id"]] = DocEvidence(d)
    pdf_ids = [i for i, ev in by_doc.items() if ev.doc["file_ext"] == "pdf"]
    if pdf_ids:
        for r in db.leer("pages", ["page_id", "doc_id", "page_no", "page_type", "overview_path", "text_quality", "route"],
                         igual={"preproc_version": preproc_version}, en={"doc_id": pdf_ids}, orden=["page_id"]):
            r["page_no"] = int(r["page_no"])
            by_doc[r["doc_id"]].pages.append(r)
        page_ids = {p["page_id"] for ev in by_doc.values() for p in ev.pages}
        for r in db.leer("text_spans", ["doc_id", "page_id", "text", "bbox_pt", "unit_hint", "token_kind", "is_visible"],
                         en={"doc_id": pdf_ids}, orden=["span_id"]):
            if (r["page_id"] in page_ids and r["text"] is not None and (r["token_kind"] or "") != "SYMBOL"
                    and r["is_visible"] is not False):
                by_doc[r["doc_id"]].lines.append(Line(r["doc_id"], r["page_id"], r["text"], _bbox(r["bbox_pt"]),
                                                      r["unit_hint"]))
        for r in db.leer("detected_tables", ["doc_id", "page_id", "table_kind_guess", "header", "cells", "method"],
                         en={"doc_id": pdf_ids}, orden=["table_id"]):
            if r["page_id"] in page_ids:
                by_doc[r["doc_id"]].tables.append({"page_id": r["page_id"], "table_kind_guess": r["table_kind_guess"],
                                                   "header": _j(r["header"]), "cells": _j(r["cells"]),
                                                   "method": r["method"]})
        for r in db.leer("page_regions", ["doc_id", "page_id", "region_type", "title_text", "bbox_pt"],
                         en={"doc_id": pdf_ids}, orden=["region_id"]):
            if r["page_id"] in page_ids and r["title_text"] is not None:
                by_doc[r["doc_id"]].regions.append({"page_id": r["page_id"], "region_type": r["region_type"],
                                                    "title_text": r["title_text"], "bbox": _bbox(r["bbox_pt"])})
    out: dict[str, list[DocEvidence]] = defaultdict(list)
    for ev in by_doc.values():
        out[ev.doc["tag"].upper()].append(ev)
    return dict(out)


def parse_ts(v) -> datetime | None:
    if v is None or isinstance(v, datetime):
        return v
    s = str(v).replace("Z", "+00:00").replace(" ", "T", 1)
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def equipment_from_row(r: dict) -> dict:
    e = {c: r.get(c) for c in EQUIPMENT_COLS}
    e["labels_confidence"] = float(e["labels_confidence"]) if e["labels_confidence"] is not None else None
    e["signals_agree"] = _bool(e["signals_agree"])
    e["label_version"] = int(e["label_version"]) if e["label_version"] is not None else None
    e["classified_at"] = parse_ts(e["classified_at"])
    e["created_at"] = parse_ts(e["created_at"])
    return e


def load_equipment(db, tags: list[str] | None = None) -> dict[str, dict]:
    """Equipos ya clasificados, por TAG en mayúsculas. Los que solo ha dado de alta el registro (sin etiquetas
    todavía) no cuentan: para la clasificación es como si no existieran."""
    wanted = {t.upper() for t in tags} if tags else None
    out = {}
    for r in db.leer("equipment", EQUIPMENT_COLS):
        if r["tag"] and r["classification_status"] and (wanted is None or r["tag"].upper() in wanted):
            out[r["tag"].upper()] = equipment_from_row(r)
    return out


def load_profiles(db) -> list[dict]:
    rows = db.leer("processing_profiles", ["profile_id", "match_family", "match_classes", "is_fallback", "active"],
                   orden=["profile_id"])
    return [{"profile_id": r["profile_id"], "match_family": r["match_family"],
             "match_classes": _j(r["match_classes"]) or [], "is_fallback": _bool(r["is_fallback"]),
             "active": _bool(r["active"])} for r in rows]

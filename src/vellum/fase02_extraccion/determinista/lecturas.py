"""Constructor de lecturas de la capa A: cada dato con su cita (fragmento, celda o nombre del fichero).

Parte de ``vellum.fase02_extraccion.determinista`` (viene de ``extract/deterministic.py``)."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from vellum.fase02_extraccion.evidencia import Evidence


DOC_CONF = {"GA": 0.9, "VESOR": 0.85, "HDM": 0.8, "ESTRUCTURA": 0.6}
DOC_TYPE = {"GA": "GA", "HDM": "DATASHEET", "VESOR": "ORIENTATION", "ESTRUCTURA": "STRUCTURE"}


# ------------------------------------------------------------------ constructor de lecturas
SPAN_METHOD = {"FONT_MAP_FIX": "DECODED_TEXT", "OCR": "OCR"}
TABLE_METHOD = {"PDF_TEXT": "PDF_TEXT", "FONT_MAP_FIX": "DECODED_TEXT", "OCR_TESSERACT": "OCR", "AZURE_DI": "OCR",
                "VISION_PENDING": "OCR"}


@dataclass
class Readings:
    job: dict
    ev: Evidence
    items: list[dict] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)
    seq: int = 0              # lecturas creadas (no las que quedan): quitar una no debe repetir el rid de la siguiente

    def _rid(self) -> str:
        rid = "r:" + uuid.uuid5(uuid.NAMESPACE_URL, f"{self.job['job_id']}|{self.seq}").hex[:16]
        self.seq += 1
        return rid

    def _conf(self, doc_id: str, base: float) -> float:
        return round(base * DOC_CONF.get(self.ev.roles.get(doc_id, "GA"), 0.7) / 0.9, 3)

    def add(self, entity: str, key: str, fld: str, *, value: float | None = None, text: str | None = None,
            state: str = "VALUE", unit: str | None = None, datum: str | None = None, raw: str | None = None,
            span: dict | None = None, cell: tuple[dict, int, int] | None = None, doc_id: str | None = None,
            method: str | None = None, conf: float = 0.8, note: str | None = None) -> dict:
        if state != "VALUE":
            value, text, unit = None, None, None
        base = {"rid": self._rid(), "entity": entity, "key": key, "field": fld, "value": value, "text": text,
                "unit": unit, "state": state, "datum": datum, "note": note, "row": None, "col": None}
        if span is not None:
            m = method or ("OCR" if span.get("source", "PDF_TEXT") != "PDF_TEXT"
                           else SPAN_METHOD.get(span.get("decode_method") or "NONE", "PDF_TEXT"))
            b = span["bbox_pt"]
            base.update(raw=raw if raw is not None else span.get("text") or "", method=m, doc_id=span["doc_id"],
                        page_id=span["page_id"], preproc_version=self.job.get("preproc_version"),
                        bbox=[b["x0"], b["y0"], b["x1"], b["y1"]], ref=span["span_id"], ref_type="SPAN",
                        conf=self._conf(span["doc_id"], conf))
        elif cell is not None:
            t, r, c = cell
            m = method or TABLE_METHOD.get(t.get("method") or "PDF_TEXT", "OCR")
            b = t["bbox_pt"]
            base.update(raw=raw if raw is not None else t["cells"][r][c], method=m, doc_id=t["doc_id"],
                        page_id=t["page_id"], preproc_version=self.job.get("preproc_version"),
                        bbox=[b["x0"], b["y0"], b["x1"], b["y1"]], ref=f"{t['table_id']}_r{r:02d}_c{c:02d}",
                        ref_type="TABLE_CELL", row=r, col=c, conf=self._conf(t["doc_id"], conf))
        else:
            base.update(raw=raw or "", method=method or "FILENAME", doc_id=doc_id or self.job["ga_doc_id"],
                        page_id=None, preproc_version=None, bbox=None, ref=None, ref_type=None, conf=conf)
        base["data_alert"] = base["method"] in ("DECODED_TEXT", "OCR", "VISION")
        key = (entity, key, fld, base["doc_id"], base.get("ref"), base.get("page_id"))
        for r in self.items:      # una lectura por (dato, cita): dos reglas que leen lo mismo no la duplican
            if r["ref"] and (r["entity"], r["key"], r["field"], r["doc_id"], r["ref"], r["page_id"]) == key:
                return r
        self.items.append(base)
        return base

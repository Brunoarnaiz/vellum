"""``DeterministicExtractor``: recorre los documentos de la orden y aplica las reglas de cada módulo.

Parte de ``vellum.fase02_extraccion.determinista`` (viene de ``extract/deterministic.py``)."""
from __future__ import annotations

from vellum.fase02_extraccion.evidencia import Evidence
from .vocabulario import VERSION
from .pagina import set_scale
from .lecturas import DOC_CONF, DOC_TYPE, Readings
from .cotas import _elevations
from .boquillas import _drawing_marks, _nozzle_tables
from .orientaciones import _orientations
from .etiquetas import _labels
from .carcasa import _class_seen, _datasheet_rows, _shell_heads, _supports


# ------------------------------------------------------------------ extractor
class DeterministicExtractor:
    kind = "DETERMINISTIC"
    version = VERSION

    def extract(self, ev: Evidence, profile: dict, equipment: dict | None = None) -> dict:
        """Devuelve el JSON crudo (capa A) de una orden."""
        job = ev.job
        R = Readings(job, ev)
        horizontal = (equipment or {}).get("equipment_class") == "HORIZONTAL_VESSEL"
        tank = (equipment or {}).get("equipment_class") == "TANK"
        roles = sorted(ev.roles.items(), key=lambda kv: list(DOC_CONF).index(kv[1]) if kv[1] in DOC_CONF else 9)
        ga = ev.docs.get(job["ga_doc_id"], {})
        R.add("EQUIPMENT", "EQUIPMENT", "tag", text=job["tag"], raw=ga.get("file_name") or job["tag"],
              doc_id=job["ga_doc_id"], method="FILENAME", conf=0.6, note="TAG del nombre del fichero (cajetín borrado)")
        marks = _nozzle_tables(R, ev, roles)
        if not marks:
            marks = _drawing_marks(R, ev)
        for doc_id, role in roles:
            for page in ev.pages_of(doc_id):
                set_scale(page)
                spans = ev.spans_of(page["page_id"])
                if not spans:
                    R.trace.append(f"{role} p{page['page_no']}: sin texto legible ({page.get('route')})")
                    continue
                datum = _elevations(R, spans, marks, horizontal)
                _orientations(R, spans, marks, horizontal)
                _labels(R, spans)
                _shell_heads(R, spans, horizontal, tank, datum)
                _datasheet_rows(R, spans, tank)
                _supports(R, spans)
        cls = _class_seen(ev, R)
        docs = [{"doc_id": d, "doc_type": DOC_TYPE.get(r, "OTHER"), "rev": ev.docs.get(d, {}).get("rev"),
                 "data_alert": ev.docs.get(d, {}).get("data_alert")} for d, r in roles]
        out = {"schema": "ga2model.readings/1.0", "job_id": job["job_id"], "tag": job["tag"], "rev": int(job["rev"] or 0),
               "profile_id": job["profile_id"],
               "extractor": {"kind": "DETERMINISTIC", "version": self.version, "model": None,
                             "preproc_version": job.get("preproc_version") or "v1"},
               "documents": docs, "readings": R.items}
        if cls:
            out["class_seen"] = cls
        return out, R.trace

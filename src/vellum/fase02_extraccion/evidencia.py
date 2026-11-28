"""Evidencia de una orden: lo que el extractor lee de las tablas de la fase 01 por los doc_id de la orden (GA, HDM,
VESOR, ESTRUCTURA).

Viene de hack-tc03: ``extract/evidence.py`` y la lectura de ``evidence()`` de ``LocalBackend`` (``extract/worker.py``)
y ``DatabricksBackend`` (``extract/databricks_backend.py``), que aquí hace ``core/almacen``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from vellum.core.almacen import Almacen

ROLES = {"ga_doc_id": "GA", "hdm_doc_id": "HDM", "vesor_doc_id": "VESOR", "estructura_doc_id": "ESTRUCTURA"}


@dataclass
class Evidence:
    job: dict
    docs: dict[str, dict]                      # doc_id → fila de documents
    roles: dict[str, str]                      # doc_id → GA · HDM · VESOR · ESTRUCTURA
    pages: list[dict] = field(default_factory=list)
    regions: list[dict] = field(default_factory=list)
    spans: list[dict] = field(default_factory=list)
    tables: list[dict] = field(default_factory=list)
    tiles: list[dict] = field(default_factory=list)

    def doc_of_role(self, role: str) -> str | None:
        return next((d for d, r in self.roles.items() if r == role), None)

    def pages_of(self, doc_id: str) -> list[dict]:
        return sorted((p for p in self.pages if p["doc_id"] == doc_id), key=lambda p: p["page_no"])

    def spans_of(self, page_id: str, visible_only: bool = True) -> list[dict]:
        return [s for s in self.spans if s["page_id"] == page_id and (s.get("is_visible", True) or not visible_only)
                and (s.get("text") or "").strip()]

    def tables_of(self, doc_id: str | None = None, kind: str | None = None) -> list[dict]:
        return [t for t in self.tables if (doc_id is None or t["doc_id"] == doc_id)
                and (kind is None or t.get("table_kind_guess") == kind)]

    def regions_of(self, page_id: str, prefix: str = "") -> list[dict]:
        return [r for r in self.regions if r["page_id"] == page_id and (r.get("region_type") or "").startswith(prefix)]


def job_doc_ids(job: dict) -> dict[str, str]:
    return {job[c]: role for c, role in ROLES.items() if job.get(c)}


# Orden estable de las filas (Postgres no garantiza ninguno sin ORDER BY): el extractor recorre las listas en orden y
# algunas reglas se quedan con la primera coincidencia.
ORDEN = {"documents": ["doc_id"], "pages": ["doc_id", "page_no"], "page_regions": ["region_id"],
         "text_spans": ["span_id"], "detected_tables": ["table_id"], "page_tiles": ["tile_id"]}


def cargar_evidencia(db: Almacen, job: dict) -> Evidence:
    """Lee del almacén lo que cita la orden: sus documentos, las páginas de su versión del preprocesado y las
    regiones, fragmentos, tablas y recortes de esas páginas."""
    roles = job_doc_ids(job)
    ids = sorted(roles)
    docs = {d["doc_id"]: d for d in db.leer("documents", en={"doc_id": ids}, orden=ORDEN["documents"])}
    pv = job.get("preproc_version") or "v1"
    pages = db.leer("pages", igual={"preproc_version": pv}, en={"doc_id": ids}, orden=ORDEN["pages"])
    pids = [p["page_id"] for p in pages]
    for d in docs.values():           # alerta del documento (si no la trae, se deduce de las rutas de sus páginas)
        if d.get("data_alert") is None:
            routes = [p["route"] for p in pages if p["doc_id"] == d["doc_id"]]
            d["data_alert"] = any(r != "PDF_TEXT" for r in routes) if routes else None
    hijas = {t: db.leer(t, en={"page_id": pids}, orden=ORDEN[t])
             for t in ("page_regions", "text_spans", "detected_tables", "page_tiles")}
    return Evidence(job=job, docs=docs, roles=roles, pages=pages, regions=hijas["page_regions"],
                    spans=hijas["text_spans"], tables=hijas["detected_tables"], tiles=hijas["page_tiles"])

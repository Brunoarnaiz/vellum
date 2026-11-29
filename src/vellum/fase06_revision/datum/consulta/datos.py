"""De dónde salen los datos de las consultas. Solo lectura: Datum nunca escribe aquí.

* ``DatosAlmacen`` — la fuente de verdad: la versión vigente de ``extracted_fields`` por (tag, rev) y, para buscar
  sin RAG en el documento de origen, ``documents``, ``table_cells`` y ``text_spans``. Todo por ``core.almacen``, así
  que vale igual con Supabase que con el almacén local.
* ``DatosMemoria`` — en memoria, para los tests y la batería de preguntas.

Viene de ``rag/datos.py`` de hack-tc03. Las consultas eran SQL de Databricks (QUALIFY, ``array_contains``,
``collect_list``); aquí se lee con ``leer`` y se filtra en Python con la misma semántica: mismo orden, mismos
límites y mismos recortes de texto. Sin las fuentes de prueba ``LecturasDatabricks`` y ``CamposConRespaldo`` (las
lecturas del extractor mientras la fase 03 no había volcado el equipo): un equipo sin ``extracted_fields`` responde
SIN_DATOS.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from .texto import compacto

TTL = 120.0      # segundos que se guarda lo leído (el ingeniero puede modificar la versión durante el chat)


@dataclass
class Version:
    tag: str
    rev: int | None
    json_id: str
    origen: str                       # VALIDATED · MODIFIED · MEMORIA
    campos: list[dict]
    validated_extraction_id: str | None = None
    modification_id: str | None = None
    _indice: dict[tuple[str, str], list[dict]] = field(default_factory=dict, repr=False)

    def indice(self) -> dict[tuple[str, str], list[dict]]:
        """(entity_type, field_name) → campos (uno por clave de entidad)."""
        if not self._indice:
            for f in self.campos:
                self._indice.setdefault((f.get("entity_type"), f.get("field_name")), []).append(f)
        return self._indice

    def claves(self, entidad: str | None = None) -> list[str]:
        vistas: list[str] = []
        for f in self.campos:
            if (entidad is None or f.get("entity_type") == entidad) and f.get("entity_key") not in vistas:
                vistas.append(f.get("entity_key"))
        return [k for k in vistas if k]

    def tipo_de_clave(self, clave: str) -> str | None:
        return next((f.get("entity_type") for f in self.campos if f.get("entity_key") == clave), None)

    def documentos(self) -> list[str]:
        return sorted({f["source_doc_id"] for f in self.campos if f.get("source_doc_id")})


class Datos:
    """Interfaz. Sin documentos de origen (``DatosMemoria``), la búsqueda sin RAG no encuentra nada."""

    def tags(self) -> list[str]:
        raise NotImplementedError

    def versiones(self, tag: str, rev: int | None = None) -> list[Version]:
        raise NotImplementedError

    def documentos(self, tag: str, rev: int | None) -> list[dict]:
        return []

    def evidencia(self, ref: str) -> dict | None:
        return None

    def fila_tabla(self, table_id: str, row_idx: int) -> list[dict]:
        return []

    def filas_por_clave(self, doc_ids: list[str], clave: str, limite: int = 4) -> list[dict]:
        return []

    def buscar_celdas(self, doc_ids: list[str], terminos: list[str], cabecera: list[str] | None = None,
                      clave: str | None = None, limite: int = 25) -> list[dict]:
        return []

    def buscar_fragmentos(self, doc_ids: list[str], terminos: list[str], limite: int = 15) -> list[dict]:
        return []


class DatosMemoria(Datos):
    def __init__(self, versiones: list[Version], tags: list[str] | None = None):
        self._v = versiones
        self._tags = tags or sorted({v.tag for v in versiones})

    def tags(self) -> list[str]:
        return self._tags

    def versiones(self, tag: str, rev: int | None = None) -> list[Version]:
        return [v for v in self._v if v.tag == tag and (rev is None or v.rev == rev)]


# ---------------------------------------------------------------------------- almacén

def _bbox(v: Any) -> dict | None:
    if v is None:
        return None
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return None
    if isinstance(v, dict):
        return {k: v.get(k) for k in ("x0", "y0", "x1", "y1")}
    if isinstance(v, (list, tuple)) and len(v) == 4:
        return dict(zip(("x0", "y0", "x1", "y1"), v))
    return None


def _corta(texto: str | None, n: int) -> str | None:
    return None if texto is None else texto[:n]


def _contiene(valor: str | None, terminos: list[str]) -> bool:
    """El LIKE '%término%' sin distinguir mayúsculas de hack-tc03 (hasta 10 términos)."""
    v = (valor or "").lower()
    return any(t.lower() in v for t in terminos[:10])


def _mas_reciente(filas: list[dict]) -> dict:
    """La fila con created_at más reciente (nulos al final, como Spark) y, a igualdad, el json_id mayor."""
    return max(filas, key=lambda r: (r.get("created_at") is not None, r.get("created_at") or "", r["json_id"]))


class DatosAlmacen(Datos):
    """Lo que ve Datum en el almacén. ``db`` es un ``vellum.core.almacen.Almacen``."""

    def __init__(self, db):
        self.db = db
        self._cache: dict[tuple, tuple[float, Any]] = {}

    def _cacheado(self, clave: tuple, fn):
        hit = self._cache.get(clave)
        if hit and time.monotonic() - hit[0] < TTL:
            return hit[1]
        val = fn()
        self._cache[clave] = (time.monotonic(), val)
        return val

    # -------------------------------------------------------------- catálogo

    def tags(self) -> list[str]:
        return self._cacheado(("tags",), lambda: sorted(
            r["tag"] for r in self.db.leer("equipment", ["tag"]) if r["tag"] is not None))

    def versiones(self, tag: str, rev: int | None = None) -> list[Version]:
        return self._cacheado(("v", tag, rev), lambda: self._leer_versiones(tag, rev))

    def _leer_versiones(self, tag: str, rev: int | None) -> list[Version]:
        igual = {"tag": tag} | ({"rev": rev} if rev is not None else {})
        filas = self.db.leer("extracted_fields", ["json_id", "tag", "rev", "source_table", "validated_extraction_id",
                                                  "modification_id", "created_at", "fields"], igual=igual)
        por_rev: dict[Any, list[dict]] = {}
        for r in filas:
            por_rev.setdefault(r["rev"], []).append(r)
        out = []
        for r in sorted((_mas_reciente(fs) for fs in por_rev.values()),
                        key=lambda r: (r["rev"] is None, r["rev"] or 0)):
            campos = [dict(f) for f in (r["fields"] or [])]
            for f in campos:
                f["source_bbox_pt"] = _bbox(f.get("source_bbox_pt"))
            out.append(Version(r["tag"], r["rev"], r["json_id"], r["source_table"] or "VALIDATED", campos,
                               validated_extraction_id=r["validated_extraction_id"],
                               modification_id=r["modification_id"]))
        return out

    def documentos(self, tag: str, rev: int | None) -> list[dict]:
        # is_latest no: el GA rev 1 no es el último y también se consulta
        filas = [r for r in self.db.leer("documents", ["doc_id", "doc_type", "rev", "data_alert", "file_name"],
                                         igual={"tag": tag})
                 if (r["doc_type"] or "") != "REFERENCE_MODEL" and (rev is None or r["rev"] is None or r["rev"] == rev)]
        filas.sort(key=lambda r: (r["doc_type"] is None, r["doc_type"] or "", r["rev"] is None, r["rev"] or 0))
        return [{"doc_id": r["doc_id"], "doc_type": r["doc_type"], "rev": r["rev"],
                 "data_alert": r["data_alert"] is True, "file_name": r["file_name"]} for r in filas]

    # -------------------------------------------------------------- evidencia

    def evidencia(self, ref: str) -> dict | None:
        span = self.db.leer("text_spans", ["span_id", "doc_id", "page_id", "text", "bbox_pt", "region_id",
                                           "decode_method"], igual={"span_id": ref})
        if span:
            s = span[0]
            return {"tipo": "SPAN", "ref": s["span_id"], "doc_id": s["doc_id"], "page_id": s["page_id"],
                    "texto": s["text"], "bbox_pt": _bbox(s["bbox_pt"]), "metodo": s["decode_method"],
                    "region_id": s["region_id"]}
        celda = self.db.leer("table_cells", ["cell_id", "doc_id", "page_id", "text", "bbox_pt", "method", "table_id",
                                             "row_idx"], igual={"cell_id": ref})
        if not celda:
            return None
        c = celda[0]
        out = {"tipo": "TABLE_CELL", "ref": c["cell_id"], "doc_id": c["doc_id"], "page_id": c["page_id"],
               "texto": c["text"], "bbox_pt": _bbox(c["bbox_pt"]), "metodo": c["method"],
               "table_id": c["table_id"], "row_idx": c["row_idx"]}
        if out["row_idx"] is not None:
            out["fila"] = self.fila_tabla(c["table_id"], c["row_idx"])
        return out

    def fila_tabla(self, table_id: str, row_idx: int) -> list[dict]:
        filas = self.db.leer("table_cells", ["col_idx", "header_text", "text", "column_role", "cell_id", "bbox_pt",
                                             "value_state", "row_key"],
                             igual={"table_id": table_id, "row_idx": row_idx})
        filas.sort(key=lambda r: (r["col_idx"] is None, r["col_idx"] or 0))
        return [{"col": r["col_idx"], "cabecera": r["header_text"], "texto": r["text"], "papel": r["column_role"],
                 "cell_id": r["cell_id"], "bbox_pt": _bbox(r["bbox_pt"]), "estado": r["value_state"],
                 "row_key": r["row_key"]} for r in filas]

    # -------------------------------------------------------------- búsqueda sin RAG

    def _celdas(self, doc_ids: list[str]) -> list[dict]:
        ids = tuple(sorted({d for d in doc_ids if d}))
        return self._cacheado(("celdas", ids), lambda: sorted(
            self.db.leer("table_cells", ["cell_id", "doc_id", "page_id", "table_id", "row_idx", "col_idx", "row_key",
                                         "header_text", "text", "bbox_pt", "is_header"], en={"doc_id": ids}),
            key=lambda r: (r["doc_id"], r["page_id"] or "", r["table_id"] or "", r["row_idx"] or 0,
                           r["col_idx"] or 0)))

    def _spans(self, doc_ids: list[str]) -> list[dict]:
        ids = tuple(sorted({d for d in doc_ids if d}))
        return self._cacheado(("spans", ids), lambda: sorted(
            self.db.leer("text_spans", ["span_id", "doc_id", "page_id", "text", "bbox_pt"], en={"doc_id": ids}),
            key=lambda r: (r["doc_id"], r["page_id"] or "", r["span_id"])))

    def filas_por_clave(self, doc_ids: list[str], clave: str, limite: int = 4) -> list[dict]:
        """Filas de tabla de esos documentos cuya marca de fila (o primera columna) es la clave exacta."""
        if not doc_ids:
            return []
        k = compacto(clave)
        vistas: list[tuple] = []
        for r in self._celdas(doc_ids):
            if compacto(r["row_key"]) == k or (r["col_idx"] == 0 and compacto(r["text"]) == k):
                fila = (r["table_id"], r["row_idx"], r["doc_id"], r["page_id"])
                if fila not in vistas:
                    vistas.append(fila)
                    if len(vistas) == int(limite):
                        break
        return [{"table_id": t, "row_idx": i, "doc_id": d, "page_id": p, "celdas": self.fila_tabla(t, i)}
                for t, i, d, p in vistas]

    def buscar_celdas(self, doc_ids: list[str], terminos: list[str], cabecera: list[str] | None = None,
                      clave: str | None = None, limite: int = 25) -> list[dict]:
        """Celdas cuyo texto o cabecera contiene alguno de los términos; con ``cabecera``, las de esa columna."""
        if not doc_ids or not (terminos or cabecera):
            return []
        k = compacto(clave) if clave else None
        out = []
        for r in self._celdas(doc_ids):
            if not r["text"] or r["is_header"]:
                continue
            if terminos and not (_contiene(r["text"], terminos) or _contiene(r["header_text"], terminos)):
                continue
            if cabecera and not _contiene(r["header_text"], cabecera):
                continue
            if k is not None and compacto(r["row_key"]) != k:
                continue
            out.append({"cell_id": r["cell_id"], "doc_id": r["doc_id"], "page_id": r["page_id"],
                        "table_id": r["table_id"], "row_idx": r["row_idx"], "row_key": _corta(r["row_key"], 80),
                        "cabecera": _corta(r["header_text"], 120), "texto": _corta(r["text"], 300),
                        "bbox_pt": _bbox(r["bbox_pt"])})
            if len(out) == int(limite):
                break
        return out

    def buscar_fragmentos(self, doc_ids: list[str], terminos: list[str], limite: int = 15) -> list[dict]:
        """Fragmentos de texto con alguno de los términos y lo que les sigue en su misma línea (la etiqueta
        «DESIGN PRESSURE» sola no sirve: el valor está a su derecha)."""
        if not doc_ids or not terminos:
            return []
        spans = self._spans(doc_ids)
        hits = [s for s in spans if _contiene(s["text"], terminos)][:int(limite)]
        por_pagina: dict[str, list[dict]] = {}
        for s in spans:
            if _bbox(s["bbox_pt"]):
                por_pagina.setdefault(s["page_id"], []).append(s)
        out = []
        for h in hits:
            hb = _bbox(h["bbox_pt"])
            linea = []
            if hb:
                yc = (hb["y0"] + hb["y1"]) / 2
                for s in por_pagina.get(h["page_id"], []):
                    sb = _bbox(s["bbox_pt"])
                    if abs((sb["y0"] + sb["y1"]) / 2 - yc) < 4 and hb["x0"] <= sb["x0"] < hb["x0"] + 600:
                        linea.append((sb["x0"], s["text"] or ""))
            out.append({"span_id": h["span_id"], "doc_id": h["doc_id"], "page_id": h["page_id"], "texto": h["text"],
                        "bbox_pt": hb, "linea": " ".join(t for _, t in sorted(linea) if t)[:300]})
        return out

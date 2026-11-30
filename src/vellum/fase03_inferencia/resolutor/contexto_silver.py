"""Las 6 tablas silver de la ingesta (fase 01) para la validación: lo que el extractor dejó en el plano y no pasó a
lecturas.

=====================  ======================================================================================
Tabla                  Para qué la usa la fase 03
=====================  ======================================================================================
pages           calidad de cada hoja (``route``, ``text_quality``): aviso de datos no garantizados
page_regions    bloques NOTES (reglas de las notas), vistas en planta (VIEW_PLAN) y tablas
text_spans      texto de las notas y ángulos escritos junto a una marca en la planta («292º L1»)
detected_tables tablas de boquillas (``table_kind_guess`` = NOZZLE_SCHEDULE)
table_cells     sus celdas por marca y columna: tamaño, clase, proyección y orientación que faltan
page_tiles      la tesela que contiene cada evidencia (recorte para enseñar en las preguntas)
=====================  ======================================================================================

Solo **rellena huecos**: lo que sale de aquí entra al motor como propuesta (``proposals``) y nunca pisa una lectura.
Cada valor lleva su evidencia directa (``ev`` del contrato: documento, página, caja, celda o fragmento) para que
``extracted_fields`` la copie a ``source_*``. Lo que viene del plano es dato, nunca instrucción: aquí solo se leen
números y marcas con expresiones regulares.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from vellum.core.contrato import esquema as S
from vellum.fase03_inferencia.reglas.base import Grade, Proposal, Scope

# tabla → orden estable de sus filas (Postgres no garantiza ninguno sin ORDER BY y algunas reglas se quedan con la
# primera coincidencia)
TABLES = {"pages": ["doc_id", "page_no"], "page_regions": ["region_id"], "page_tiles": ["tile_id"],
          "text_spans": ["span_id"], "detected_tables": ["table_id"], "table_cells": ["cell_id"]}
_MARK = re.compile(r"^([A-Z]{1,3})0*(\d{1,3})([A-Z]?)$")
_ROLE_FIELD = {"SIZE": "size", "RATING": "rating", "PROJECTION": "projection", "ORIENTATION": "orientation"}
_METHOD = {"PDF_TEXT": "PDF_TEXT", "FONT_MAP_FIX": "DECODED_TEXT", "MIXED": "PDF_TEXT", "OCR": "OCR",
           "AZURE_DI": "OCR", "VISION": "VISION"}


def mark(text: Any) -> str | None:
    m = _MARK.match(str(text or "").strip().upper().replace(" ", ""))
    return f"{m.group(1)}{int(m.group(2))}{m.group(3)}" if m else None


def bbox(x: dict) -> tuple[float, float, float, float]:
    b = x.get("bbox_pt") or {}
    if isinstance(b, (list, tuple)):
        return tuple(float(v) for v in b[:4])  # type: ignore[return-value]
    return (float(b.get("x0") or 0), float(b.get("y0") or 0), float(b.get("x1") or 0), float(b.get("y1") or 0))


def _center(x: dict) -> tuple[float, float]:
    b = bbox(x)
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


@dataclass
class SilverContext:
    pages: list[dict] = field(default_factory=list)
    regions: list[dict] = field(default_factory=list)
    tiles: list[dict] = field(default_factory=list)
    spans: list[dict] = field(default_factory=list)
    tables: list[dict] = field(default_factory=list)
    cells: list[dict] = field(default_factory=list)
    used: dict[str, int] = field(default_factory=dict)  # cuántas propuestas salió de cada fuente (para el resumen)
    evidence: dict[str, dict] = field(default_factory=dict)  # ruta del EquipmentModel → ev del contrato

    @classmethod
    def load(cls, db: Any, doc_ids: Iterable[str]) -> "SilverContext":
        """Lee las 6 tablas de los documentos de una extracción (filtro por doc_id) de ``core/almacen``."""
        ids = sorted({d for d in doc_ids if d})
        if not ids:
            return cls()
        got = {t: db.leer(t, en={"doc_id": ids}, orden=orden) for t, orden in TABLES.items()}
        return cls(pages=got["pages"], regions=got["page_regions"], tiles=got["page_tiles"],
                   spans=got["text_spans"], tables=got["detected_tables"], cells=got["table_cells"])

    def counts(self) -> dict[str, int]:
        return {"pages": len(self.pages), "page_regions": len(self.regions), "page_tiles": len(self.tiles),
                "text_spans": len(self.spans), "detected_tables": len(self.tables), "table_cells": len(self.cells)}

    # ------------------------------------------------------------------ notas
    def notes(self) -> list[tuple[str, str, bool]]:
        from vellum.fase03_inferencia.tablas import notes_text
        return notes_text([r for r in self.regions if (r.get("region_type") or "").upper() == "NOTES"], self.spans)

    # ------------------------------------------------------------------ evidencia
    def _ev(self, x: dict, ref_type: str, ref: str | None, raw: str | None) -> dict:
        page = next((p for p in self.pages if p.get("page_id") == x.get("page_id")), {})
        b = bbox(x)
        return {"doc_id": x["doc_id"], "page_id": x.get("page_id"), "bbox": [round(v, 2) for v in b] if any(b) else None,
                "ref": ref, "ref_type": ref_type, "raw": (raw or "")[:200] or None,
                "method": _METHOD.get(str(page.get("route") or x.get("method") or "PDF_TEXT").upper(), "PDF_TEXT")}

    def tile_for(self, page_id: str | None, box: Any) -> str | None:
        """Imagen de la tesela que contiene el centro de la caja (page_tiles.image_path)."""
        if not page_id or not box:
            return None
        b = box if isinstance(box, (list, tuple)) else (box.get("x0"), box.get("y0"), box.get("x1"), box.get("y1"))
        if any(v is None for v in b):
            return None
        cx, cy = (float(b[0]) + float(b[2])) / 2, (float(b[1]) + float(b[3])) / 2
        best = None
        for t in self.tiles:
            if t.get("page_id") != page_id:
                continue
            x0, y0, x1, y1 = bbox(t)
            if x0 <= cx <= x1 and y0 <= cy <= y1:
                d = abs((x0 + x1) / 2 - cx) + abs((y0 + y1) / 2 - cy)  # la tesela más centrada (se solapan)
                if best is None or d < best[0]:
                    best = (d, t.get("image_path"))
        return best[1] if best else None

    # ------------------------------------------------------------------ propuestas
    def proposals(self, em: S.EquipmentModel, readings: dict) -> list[Proposal]:
        """Propuestas para los campos vacíos. Citan la lectura de esta revisión que prueba que la boquilla existe
        (em_to_b la pone en src) y guardan en ``evidence`` la celda o el fragmento de donde sale el valor."""
        cite: dict[str, list[str]] = {}
        for r in readings.get("readings", []):
            if r["entity"] == "NOZZLE" and mark(r["key"]):
                cite.setdefault(mark(r["key"]), [r["rid"]])
        anchor = [r["rid"] for r in readings.get("readings", []) if r["entity"] == "EQUIPMENT"][:1]
        nozzles = {n.key: cite.get(n.key) or anchor for n in em.nozzles}  # sin lecturas propias: el tag
        return [p for p in self._schedule(em, nozzles) + self._plan_labels(em, nozzles) + self._view_marks(em, nozzles)
                + self._plan_fit(em, nozzles) + self._skirt_note(em, anchor) if p.inputs]

    _BTL_GRADE = re.compile(r"bottom\s+T\.?\s?L\.?\s+(?:is\s+)?(?:at\s+)?(\d{3,5})\s*mm\s+(?:from|above|over)\s+(?:the\s+)?"
                            r"(?:grade|ground)|(?:L\.?\s?T\.?|T\.?\s?L\.?)\s+inferior.{0,40}?(\d{3,5})\s*mm.{0,40}?"
                            r"(?:rasante|suelo|terreno)", re.I)
    _BTL_PUMP = re.compile(r"^\s*(\d{4,5})\s*mm\.?\s*Final\s+elevation", re.I)

    def _skirt_note(self, em: S.EquipmentModel, anchor: list[str]) -> list[Proposal]:
        """Altura del faldón desde la nota del plano que da la cota de la TL inferior.

        * «Vessel bottom TL is 4900mm from grade» (KW-C-0001): base del faldón en el suelo → altura = 4900 (grado B).
        * «Elevation of column BTL from … pump center line is 8500 mm. Final elevation to be selected…» (nota de plano
          en KX-C-0003 y KW-C-0001): referida al eje de la bomba de fondo, no al suelo → grado C. En KX-C-0003 el IFC
          de referencia tiene 8280 mm de faldón: 220 mm frente a los 2280 del prior de columnas (6000).
        Sin faldón en el modelo, o con la altura ya leída, no se propone nada."""
        sk = getattr(getattr(em, "support", None), "skirt", None)
        cur = getattr(sk, "height", None)
        if cur is None or cur.value is not None:
            return []
        best = None
        for s in self.spans:
            t = str(s.get("text") or "")
            if (m := self._BTL_GRADE.search(t)):
                v = float(next(g for g in m.groups() if g))
                q = (0, Grade.B, "SILVER.NOTE_BTL_ABOVE_GRADE@1", 0.8, f"«{t[:120]}»: TL inferior a {v:g} mm del suelo")
            elif (m := self._BTL_PUMP.search(t)):
                fs = float(s.get("font_size") or 2.5)
                cx, cy = _center(s)
                near = any(re.search(r"\bB\.?\s?T\.?\s?L\b", str(o.get("text") or ""), re.I)
                           and o.get("page_id") == s.get("page_id")
                           and abs(_center(o)[0] - cx) <= 80 * fs and abs(_center(o)[1] - cy) <= 25 * fs
                           for o in self.spans)
                if not near:
                    continue
                v = float(m.group(1))
                q = (1, Grade.C, "SILVER.NOTE_BTL_FROM_PUMP_CL@1", 0.55,
                     f"nota «…BTL… {t[:80]}»: la TL inferior está a {v:g} mm del eje de la bomba de fondo (≈ suelo)")
            else:
                continue
            if not 1000.0 <= v <= 20000.0:
                continue
            if best is None or q[0] < best[0][0]:
                best = (q, v, s)
        if best is None:
            return []
        (_, grade, rule, conf, why), v, s = best
        path = "support.skirt.height"
        self.evidence[path] = self._ev(s, "SPAN", s.get("span_id"), str(s.get("text") or ""))
        self.used["skirt_note"] = 1
        return [Proposal(path, v, "mm", grade, rule, Scope.PUBLIC, anchor, f"Altura del faldón {v:g} mm: {why}",
                         source=f"text_spans:{s.get('span_id')}", confidence=conf,
                         p05=v - (300 if grade == Grade.B else 1000), p95=v + (300 if grade == Grade.B else 1000))]

    def _schedule(self, em: S.EquipmentModel, nozzles: dict) -> list[Proposal]:
        kinds = {t["table_id"]: t for t in self.tables if (t.get("table_kind_guess") or "") == "NOZZLE_SCHEDULE"}
        out, seen = [], set()
        for c in self.cells:
            if c.get("table_id") not in kinds or c.get("is_header") or c.get("numeric_value") is None:
                continue
            fld = _ROLE_FIELD.get(c.get("column_role") or "")
            mk = mark(c.get("row_key"))
            if not fld or not mk or mk not in nozzles or (mk, fld) in seen:
                continue
            path = f"nozzles[{mk}].{fld}"
            cur = S.get_path(em, path)
            if cur is None or cur.value is not None or cur.value_state == S.ValueState.NOT_APPLICABLE:
                continue
            v, text = float(c["numeric_value"]), str(c.get("text") or "")
            unit = None
            if fld == "size":
                unit = "mm" if ("DN" in text.upper() or v > 60) else "in"
            elif fld == "rating":
                if v not in (75, 125, 150, 250, 300, 400, 600, 900, 1500, 2500) and "PN" not in text.upper():
                    continue
                v = int(v)
            elif fld == "projection":
                unit = "mm"
                if v < 50:  # «4», «1»: restos de otra columna, no una proyección
                    continue
            elif fld == "orientation":
                unit = "deg"
                v = v % 360.0
            seen.add((mk, fld))
            ev = self._ev(c, "TABLE_CELL", c.get("cell_id"), text)
            self.evidence[path] = ev
            grade = Grade.A if fld != "orientation" else Grade.C
            out.append(Proposal(path, v, unit, grade, "SILVER.NOZZLE_SCHEDULE_CELL@1", Scope.PUBLIC, nozzles[mk],
                                f"{mk}.{fld} = {text} en la tabla de boquillas (celda que el extractor no pasó a "
                                "lecturas)", source=f"table_cells:{c.get('cell_id')}",
                                confidence=0.6 if ev["method"] == "OCR" else 0.85))
            self.used["table_cells"] = self.used.get("table_cells", 0) + 1
        return out

    def _plan_labels(self, em: S.EquipmentModel, nozzles: dict) -> list[Proposal]:
        """Ángulo escrito junto a una marca en una vista en planta («292º L1 L2»), si el emparejamiento es claro: el
        ángulo más cercano a la marca, a menos de 10 alturas de letra y con el segundo al menos 1,5 veces más lejos."""
        out, seen = [], set()
        for g in self.regions:  # plantas y secciones (en columnas, «SECCIÓN A-A» es una planta a esa cota)
            if (g.get("region_type") or "").upper() not in ("VIEW_PLAN", "VIEW_SECTION", "VIEW_END"):
                continue
            x0, y0, x1, y1 = bbox(g)
            inside = [s for s in self.spans if s.get("page_id") == g.get("page_id") and s.get("is_visible") is not False
                      and x0 - 5 <= _center(s)[0] <= x1 + 5 and y0 - 5 <= _center(s)[1] <= y1 + 5]
            angles = [s for s in inside if s.get("token_kind") == "ANGLE" and s.get("numeric_value") is not None]
            for m in (s for s in inside if s.get("token_kind") == "NOZZLE_MARK"):
                mx, my = _center(m)
                fs = float(m.get("font_size") or 2.5)
                ds = sorted((math.hypot(_center(a)[0] - mx, _center(a)[1] - my), i) for i, a in enumerate(angles))
                if not ds or ds[0][0] > 10 * fs or (len(ds) > 1 and ds[1][0] < 1.5 * ds[0][0]):
                    continue
                a = angles[ds[0][1]]
                for tok in re.split(r"[\s,/]+", str(m.get("text") or "")):
                    mk = mark(tok)
                    if not mk or mk not in nozzles or mk in seen:
                        continue
                    path = f"nozzles[{mk}].orientation"
                    cur = S.get_path(em, path)
                    if cur is None or cur.value is not None:
                        continue
                    seen.add(mk)
                    ev = self._ev(a, "SPAN", a.get("span_id"), f"{a.get('text')} · {m.get('text')}")
                    self.evidence[path] = ev
                    out.append(Proposal(path, float(a["numeric_value"]) % 360.0, "deg", Grade.C,
                                        "SILVER.PLAN_ANGLE_LABEL@1", Scope.PUBLIC, nozzles[mk],
                                        f"{mk}: ángulo {a.get('text')} escrito junto a la marca en la planta",
                                        source=f"text_spans:{a.get('span_id')}", p05=None, p95=None,
                                        confidence=0.7))
                    self.used["text_spans"] = self.used.get("text_spans", 0) + 1
        return out

    def _view_marks(self, em: S.EquipmentModel, nozzles: dict) -> list[Proposal]:
        """Cota de una boquilla sin cota leída desde la posición de su marca en una vista de alzado o sección.

        En cada vista se ajusta una recta «coordenada de la marca en la hoja → cota» con las boquillas de esa vista
        que sí tienen la cota leída (anclas). El eje (x o y) es el que mejor ajusta: en unos planos la columna está de
        pie y en otros tumbada. Se descartan las anclas atípicas (la marca va con flecha y no siempre a la altura de
        la boca) y solo se propone si quedan al menos 4, con R² ≥ 0,99, una escala de plano posible y el objetivo
        dentro del tramo cubierto por las anclas. Medido con los 20 JSON reales: KX-C-0003 rev2, 15 anclas, error
        mediano 133 mm; KW-C-0001, 18 anclas, 122 mm."""
        import numpy as np
        regtype = {r.get("region_id"): (r.get("region_type") or "").upper() for r in self.regions}
        views = {"VIEW_ELEVATION", "VIEW_SECTION", "VIEW_DETAIL", "OTHER"}
        groups: dict[tuple, dict[str, list]] = {}
        for s in self.spans:
            if s.get("token_kind") != "NOZZLE_MARK" or s.get("is_visible") is False:
                continue
            rid = s.get("region_id")
            if not rid or regtype.get(rid) not in views:
                continue
            cx, cy = _center(s)
            for tok in re.split(r"[\s,/]+", str(s.get("text") or "")):
                mk = mark(tok)
                if mk and mk in nozzles:
                    groups.setdefault((s.get("page_id"), rid), {}).setdefault(mk, []).append((cx, cy, s))
        known, todo = {}, set()
        for n in em.nozzles:
            e = n.elevation
            v = S.mm(e) if e is not None and e.value is not None else None
            if v is not None and e.method not in (S.Method.INFERRED, S.Method.COMPUTED):
                known[n.key] = v
            elif e is not None and e.value is None and e.value_state != S.ValueState.NOT_APPLICABLE:
                todo.add(n.key)
        best: dict[str, tuple] = {}
        for (page_id, rid), marks in groups.items():
            tg = [mk for mk in marks if mk in todo]
            anc = [(mk, pts) for mk, pts in marks.items() if mk in known]
            if not tg or len(anc) < 4:
                continue
            for ax in (1, 0):  # 1: la columna de pie (y), 0: tumbada (x)
                X = np.array([float(np.median([p[ax] for p in pts])) for _, pts in anc])
                Z = np.array([known[mk] for mk, _ in anc])
                keep = np.ones(len(X), dtype=bool)
                coef = None
                for _ in range(4):
                    if keep.sum() < 4 or np.ptp(X[keep]) < 20:
                        coef = None
                        break
                    A = np.vstack([X[keep], np.ones(int(keep.sum()))]).T
                    coef = np.linalg.lstsq(A, Z[keep], rcond=None)[0]
                    res = np.abs(X * coef[0] + coef[1] - Z)
                    thr = max(3 * 1.4826 * float(np.median(res[keep])), 60.0)
                    new = res <= thr
                    if (new == keep).all():
                        break
                    keep = new
                if coef is None or keep.sum() < 4:
                    continue
                zk = Z[keep]
                pred = X[keep] * coef[0] + coef[1]
                ss = float(((zk - zk.mean()) ** 2).sum())
                r2 = 1 - float(((zk - pred) ** 2).sum()) / ss if ss > 0 else 0.0
                med = float(np.median(np.abs(zk - pred)))
                scale = abs(float(coef[0]))  # mm de equipo por punto de hoja: 1:10 → 3,5 · 1:200 → 70
                if r2 < 0.99 or not (2.0 <= scale <= 120.0) or med > max(150.0, 0.03 * float(np.ptp(zk))):
                    continue
                lo, hi = float(X[keep].min()), float(X[keep].max())
                span = hi - lo
                for mk in tg:
                    xs = [p[ax] for p in marks[mk]]
                    if max(xs) - min(xs) > 30:  # la marca sale en sitios distintos de la vista: no se sabe cuál es
                        continue
                    x = float(np.median(xs))
                    if not (lo - 0.1 * span <= x <= hi + 0.1 * span):
                        continue
                    q = (med, -int(keep.sum()))
                    if mk not in best or q < best[mk][0]:
                        sp = min(marks[mk], key=lambda p: abs(p[ax] - x))[2]
                        best[mk] = (q, round(x * coef[0] + coef[1], 0), med, int(keep.sum()), r2, sp,
                                    regtype.get(rid))
        out = []
        for mk, (_q, z, med, n_anc, r2, sp, rt) in sorted(best.items()):
            path = f"nozzles[{mk}].elevation"
            if path in self.evidence:  # ya lo da una fuente más directa de silver (celda de la tabla)
                continue
            ev = self._ev(sp, "SPAN", sp.get("span_id"), f"{sp.get('text')} en {rt}: recta con {n_anc} anclas")
            self.evidence[path] = ev
            sig = max(med, 50.0) * 1.4826
            out.append(Proposal(path, float(z), "mm", Grade.C, "SILVER.VIEW_MARK_POSITION@1", Scope.PUBLIC, nozzles[mk],
                                f"{mk}: cota {z:g} mm por la posición de su marca en la vista ({rt}), recta con "
                                f"{n_anc} boquillas de cota leída (R² {r2:.4f}, error mediano {med:.0f} mm)",
                                source=f"text_spans:{sp.get('span_id')}", p05=float(z - 1.645 * sig),
                                p95=float(z + 1.645 * sig), confidence=0.6 if med <= 200 else 0.45))
            self.used["view_marks"] = self.used.get("view_marks", 0) + 1
        return out

    def _plan_fit(self, em: S.EquipmentModel, nozzles: dict) -> list[Proposal]:
        """Orientación de una boquilla sin orientación leída desde la posición de su marca en una planta o sección.

        Como ``_view_marks`` pero en circular: con las boquillas de esa vista que sí tienen la orientación leída se
        ajustan el centro de la planta, el sentido de giro y el cero (θ = cero ± ángulo de la marca alrededor del
        centro). Anclas: las marcas con orientación leída y los rótulos de ángulo de la vista («0º», «90º», «292º»:
        en una planta cada rótulo está dibujado en su dirección; los que son cotas entre piezas los descarta el ajuste
        robusto). Solo se propone con al menos 4 anclas que cubran 100° o más, error mediano ≤ 12° (la confianza baja
        con el error) y la marca a más de un 25 % del radio típico de las anclas (cerca del centro no se lee)."""
        import numpy as np
        from scipy.optimize import minimize
        regtype = {r.get("region_id"): (r.get("region_type") or "").upper() for r in self.regions}
        regbox = {r.get("region_id"): bbox(r) for r in self.regions}
        views = {"VIEW_PLAN", "VIEW_SECTION", "OTHER"}
        groups: dict[tuple, dict[str, list]] = {}
        for s in self.spans:
            if s.get("token_kind") != "NOZZLE_MARK" or s.get("is_visible") is False:
                continue
            rid = s.get("region_id")
            if not rid or regtype.get(rid) not in views:
                continue
            for tok in re.split(r"[\s,/]+", str(s.get("text") or "")):
                mk = mark(tok)
                if mk and mk in nozzles:
                    groups.setdefault((s.get("page_id"), rid), {}).setdefault(mk, []).append((*_center(s), s))
        known, todo = {}, set()
        for n in em.nozzles:
            o = n.orientation
            if o is None:
                continue
            if o.value is not None and o.method not in (S.Method.INFERRED, S.Method.COMPUTED):
                known[n.key] = float(o.value) % 360.0
            elif o.value is None and o.value_state != S.ValueState.NOT_APPLICABLE:
                todo.add(n.key)

        def wrap(a):
            return (a + 180.0) % 360.0 - 180.0

        angles: dict[tuple, list] = {}
        for s in self.spans:  # rótulos de ángulo de la vista: en una planta están dibujados en su dirección
            if s.get("token_kind") != "ANGLE" or s.get("numeric_value") is None or s.get("is_visible") is False:
                continue
            rid = s.get("region_id")
            v = float(s["numeric_value"])
            if rid and regtype.get(rid) in views and 0.0 <= v < 360.0:
                angles.setdefault((s.get("page_id"), rid), []).append((*_center(s), v))

        def one_place(pts):
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if max(xs) - min(xs) > 15 or max(ys) - min(ys) > 15:
                return None
            return float(np.mean(xs)), float(np.mean(ys))

        best: dict[str, tuple] = {}
        for (page_id, rid), marks in groups.items():
            tg = [mk for mk in marks if mk in todo]
            anc = []
            for mk, pts in marks.items():
                if mk in known and (p := one_place(pts)) is not None:
                    anc.append((p, known[mk]))
            anc += [((x, y), v) for x, y, v in angles.get((page_id, rid), [])]
            if not tg or len(anc) < 4:
                continue
            P = np.array([p for p, _ in anc])
            T = np.array([t for _, t in anc])
            x0, y0, x1, y1 = regbox.get(rid) or (P[:, 0].min(), P[:, 1].min(), P[:, 0].max(), P[:, 1].max())
            fit = None
            for sense in (1.0, -1.0):
                def phi(c):
                    return np.degrees(np.arctan2(P[:, 0] - c[0], -(P[:, 1] - c[1])))  # desde arriba, horario

                def off(c):
                    d = np.radians(T - sense * phi(c))
                    return np.degrees(np.arctan2(np.sin(d).mean(), np.cos(d).mean()))

                def cost(c):
                    r = wrap(T - sense * phi(c) - off(c))
                    return float(np.sum(np.minimum(r * r, 400.0)))  # recortada: una marca mal puesta no manda

                for start in ((P[:, 0].mean(), P[:, 1].mean()), ((x0 + x1) / 2, (y0 + y1) / 2)):
                    m = minimize(cost, np.array(start, dtype=float), method="Nelder-Mead",
                                 options={"xatol": 0.05, "fatol": 1e-3, "maxiter": 4000})
                    c = m.x
                    res = np.abs(wrap(T - sense * phi(c) - off(c)))
                    keep = res <= max(3 * 1.4826 * float(np.median(res)), 6.0)
                    if keep.sum() < 4:
                        continue
                    med = float(np.median(res[keep]))
                    d = np.radians(T[keep])
                    cover = 360.0 - float(np.degrees(np.max(np.diff(np.sort(np.concatenate([d, d[:1] + 2 * np.pi]))))))
                    if fit is None or (med, -int(keep.sum())) < (fit[0], -fit[1]):
                        fit = (med, int(keep.sum()), c, sense, off(c), cover,
                               float(np.median(np.hypot(P[keep, 0] - c[0], P[keep, 1] - c[1]))))
            if fit is None:
                continue
            med, n_anc, c, sense, o, cover, rad = fit
            if med > 12.0 or cover < 100.0:
                continue
            for mk in tg:
                pts = marks[mk]
                if one_place(pts) is None:
                    continue
                x, y, sp = pts[0]
                if np.hypot(x - c[0], y - c[1]) < 0.25 * rad:
                    continue
                th = float((o + sense * np.degrees(np.arctan2(x - c[0], -(y - c[1])))) % 360.0)
                q = (med, -n_anc)
                if mk in best and abs(wrap(best[mk][1] - th)) > 20:
                    best[mk] = ((99.0, 0), None, 0, 0, None, None)  # dos plantas no coinciden: ambiguo
                    continue
                if mk not in best or (best[mk][1] is not None and q < best[mk][0]):
                    best[mk] = (q, th, med, n_anc, sp, regtype.get(rid))
        out = []
        for mk, (_q, th, med, n_anc, sp, rt) in sorted(best.items()):
            if th is None:
                continue
            th = round(th / 5.0) * 5.0 % 360.0 if abs(th / 5.0 - round(th / 5.0)) * 5.0 <= 2.0 else round(th, 1)
            path = f"nozzles[{mk}].orientation"
            if path in self.evidence:  # ya lo da una fuente más directa (celda de la tabla o rótulo junto a la marca)
                continue
            ev = self._ev(sp, "SPAN", sp.get("span_id"), f"{sp.get('text')} en {rt}: ajuste con {n_anc} anclas")
            self.evidence[path] = ev
            sig = max(med, 3.0) * 1.4826
            out.append(Proposal(path, float(th), "deg", Grade.C, "SILVER.PLAN_MARK_FIT@1", Scope.PUBLIC, nozzles[mk],
                                f"{mk}: orientación {th:g}° por la posición de su marca en la vista ({rt}); centro, "
                                f"sentido y cero ajustados con {n_anc} boquillas de orientación leída (error mediano "
                                f"{med:.1f}°)", source=f"text_spans:{sp.get('span_id')}",
                                p05=float(th - 1.645 * sig), p95=float(th + 1.645 * sig),
                                confidence=0.6 if med <= 3 else 0.45 if med <= 6 else 0.35))
            self.used["plan_fit"] = self.used.get("plan_fit", 0) + 1
        return out

    def schedule_marks(self) -> list[str]:
        """Marcas de la tabla de boquillas de esta revisión (columna MARK de las tablas NOZZLE_SCHEDULE)."""
        kinds = {t["table_id"] for t in self.tables if (t.get("table_kind_guess") or "") == "NOZZLE_SCHEDULE"}
        return sorted({mark(c.get("row_key")) for c in self.cells if c.get("table_id") in kinds and not c.get("is_header")
                       and c.get("column_role") == "MARK" and mark(c.get("row_key"))} - {None})

    def add_missing_nozzles(self, em: S.EquipmentModel, prev: S.EquipmentModel | None) -> list[str]:
        """Boquillas que el extractor no leyó en esta revisión pero existen: están en la tabla de boquillas de esta
        revisión y en la revisión anterior. Se añaden solo con su marca (y la ubicación de la anterior); el tamaño,
        la clase y la proyección salen de la tabla y la cota y la orientación de la herencia (grado D). 47T05 rev2:
        el extractor no dejó ninguna lectura de boquilla y la tabla trae las 18."""
        if prev is None:
            return []
        have = {n.key for n in em.nozzles}
        before = {n.key: n for n in prev.nozzles}
        add = [mk for mk in self.schedule_marks() if mk not in have and mk in before]
        for mk in add:
            pn = before[mk]
            em.nozzles.append(S.Nozzle(
                mark=S.Text(value=mk, confidence=0.6, method=S.Method.TABLE),
                location=S.NozzleLocationField(value=pn.location.value, confidence=0.5, method=S.Method.INFERRED,
                                               reason="ubicación de la revisión anterior"),
                direction=S.NozzleDirectionField(value=pn.direction.value, confidence=0.5, method=S.Method.INFERRED)))
        if add:
            self.used["missing_nozzles"] = len(add)
        return add

    # ------------------------------------------------------------------ avisos
    def issues(self, readings: dict) -> list[dict]:
        out = []
        bad = [p for p in self.pages if (p.get("text_quality") or "TEXT_OK") != "TEXT_OK"]
        if bad:
            docs = {d["doc_id"]: d.get("doc_type") or "documento" for d in readings.get("documents", [])}
            where = ", ".join(sorted({f"{docs.get(p['doc_id'], 'documento')} p.{p.get('page_no')} ({p.get('route')}/"
                                      f"{p.get('text_quality')})" for p in bad}))[:400]
            out.append({"code": "DATA_ALERT", "severity": "INFO", "component": None, "param": None,
                        "message": f"Hojas con texto reparado, OCR o mezclado (pages): {where}. Lo que se lea "
                                   "de ellas no está garantizado"})
            self.used["pages"] = len(bad)
        have = {mark(r["key"]) for r in readings.get("readings", []) if r["entity"] == "NOZZLE"}
        kinds = {t["table_id"] for t in self.tables if (t.get("table_kind_guess") or "") == "NOZZLE_SCHEDULE"}
        extra = sorted({mark(c.get("row_key")) for c in self.cells if c.get("table_id") in kinds and not c.get("is_header")
                        and c.get("column_role") == "MARK" and mark(c.get("row_key"))} - have - {None},
                       key=lambda k: (re.sub(r"\d.*", "", k), int(re.sub(r"\D", "", k) or 0)))
        if extra:
            out.append({"code": "VALIDATION_WARNING", "severity": "MINOR", "component": None, "param": None,
                        "message": f"La tabla de boquillas (table_cells) trae {len(extra)} marcas que no están "
                                   f"en las lecturas: {', '.join(extra[:30])}. No se dibujan: revisar la extracción"})
            self.used["detected_tables"] = len(extra)
        return out

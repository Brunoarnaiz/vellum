"""Capa A (lecturas) → EquipmentModel, con procedencia por campo.

Hace los pasos 1 a 3 del resolutor (json_canonico.md §3):

1. **Normalizar**: unidades del plano a las del esquema, marcas en mayúsculas sin ceros, tipos de fondo y de soporte.
2. **Convenciones**: cada cota al sistema del modelo (s desde la TL de START o desde la base de virola en tanques),
   cada ángulo a θ del modelo y cada proyección a distancia del eje a la cara.
3. **Reconciliar**: varias lecturas del mismo dato; si coinciden, READ con todas; si no, gana la de más
   precedencia y las demás quedan como alternativas (aviso CONFLICT).

El resultado es un ``EquipmentModel`` sobre el que corre la capa de inferencia, y un mapa ``prov`` que dice de qué
lecturas sale cada ruta, para escribir después la capa B con sus ``src``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from vellum.core.contrato import esquema as S
from vellum.core.contrato import unidades as U

# ---------------------------------------------------------------------------------------------------------------
# vocabulario
# ---------------------------------------------------------------------------------------------------------------
UNIT_ALIASES = {"kg/cm2_g": "kg/cm2g", "kg/cm²_g": "kg/cm2g", "kgf/cm2_g": "kg/cm2g", '"': "in", "inch": "in",
                "°": "deg", "grados": "deg"}
CLASS = {"VERTICAL_VESSEL": S.EquipmentType.VERTICAL_VESSEL, "COLUMN": S.EquipmentType.COLUMN,
         "HORIZONTAL_VESSEL": S.EquipmentType.HORIZONTAL_VESSEL, "TANK": S.EquipmentType.STORAGE_TANK,
         "PUMP": S.EquipmentType.PUMP, "COMPRESSOR": S.EquipmentType.COMPRESSOR}
HEAD_WORDS = [(r"elip|ellip|2\s*:\s*1|\bS\.?E\.?\b|semi", S.HeadType.ELLIPSOIDAL_2_1),
              (r"hemis", S.HeadType.HEMISPHERICAL),
              (r"klopper|kloepper", S.HeadType.KLOPPER), (r"korbbogen", S.HeadType.KORBBOGEN),
              (r"tori|F\s*&\s*D|flanged and dished", S.HeadType.TORISPHERICAL_ASME),
              (r"domo|dome|cupula|cúpula|spherical", S.HeadType.DOME_ROOF),
              (r"conic|cone|cónic", S.HeadType.CONICAL), (r"plan|flat", S.HeadType.FLAT)]
SUPPORT_WORDS = [(r"fald|skirt", S.SupportType.SKIRT), (r"pata|leg", S.SupportType.LEGS),
                 (r"sill|saddle", S.SupportType.SADDLES), (r"orej|lug|m[eé]nsula", S.SupportType.LUGS),
                 (r"fondo plano|flat.?bottom|losa|ring.?wall", S.SupportType.FLAT_BOTTOM)]
# lo que el extractor guarda como SUPPORT pero no es el soporte de servicio
NOT_A_SUPPORT = re.compile(r"transport|shipping|lifting|izado|weld\s*leg|throat", re.I)
FLANGE = {"WNRF": "WN", "WN": "WN", "WELDING NECK": "WN", "LWN": "LWN", "SO": "SO", "SORF": "SO", "SLIP ON": "SO",
          "BL": "BL", "BLIND": "BL", "LJ": "LJ", "SW": "SW", "NPT": "THD", "THD": "THD", "PAD": "PAD"}
FACING = {"RF": "RF", "FF": "FF", "RTJ": "RTJ", "RJ": "RTJ", "MFM": "MFM", "TG": "TG"}
ROLE = {"desliz": "SLIDING", "slid": "SLIDING", "movil": "SLIDING", "móvil": "SLIDING", "fij": "FIXED", "fix": "FIXED"}

# precedencia de fuentes (json_canonico.md §3, tabla de precedencia)
GEOMETRY_ORDER = {"HUMAN": 100, "GA": 50, "ORIENTATION": 40, "DATASHEET": 30, "STRUCTURE": 20}
ATTRIBUTE_ORDER = {"HUMAN": 100, "DATASHEET": 50, "GA": 40, "ORIENTATION": 20, "STRUCTURE": 10}
LEN_TOL, ANG_TOL = 1.0, 0.5


@dataclass
class Prov:
    """De dónde sale el valor de una ruta del EquipmentModel."""

    rids: list[str] = field(default_factory=list)
    alts: list[dict] = field(default_factory=list)  # [{"v": …, "src": [rid…], "conf": …}]
    data_alert: bool = False
    drawing_state: str | None = None  # HOLD | TBD (NOT_APPLICABLE / NOT_OBSERVED se quedan en value_state)
    value_state: str = "VALUE"
    conf: float = 0.5
    rule: str | None = None  # transformación aplicada (datum, unidad)
    raw: str | None = None
    grade: str | None = None  # si no es lectura sino cálculo sobre lecturas con incertidumbre (A–D)
    spread: float | None = None  # ± de ese cálculo, en la unidad del valor (p05–p95)
    note: str | None = None  # explicación para el aviso


@dataclass
class Resolved:
    model: S.EquipmentModel
    prov: dict[str, Prov]
    extras: dict[str, tuple[Any, Prov]]  # datos sin sitio en EquipmentModel (rol de silleta, offset, mawp…)
    issues: list[dict]
    frame: dict  # {"axis": "VERTICAL"|"HORIZONTAL", "origin": "TL_START"|"SHELL_BASE", "tank": bool}
    notes: list[tuple[str, str]]  # (doc_id, texto) de las lecturas DRAWING de notas


def _unit(u: str | None) -> str | None:
    if u is None:
        return None
    return UNIT_ALIASES.get(u.strip(), u.strip())


def _mark(k: str) -> str:
    k = str(k).strip().upper().replace(" ", "")
    return re.sub(r"(?<=[A-Z])0+(?=\d)", "", k)


def _match(words, text: str | None):
    t = (text or "").lower()
    for rx, v in words:
        if re.search(rx, t, re.I):
            return v
    return None


def _num(r: dict, unit_target: str | None = None) -> float | None:
    v = r.get("value")
    if v is None:
        return None
    u = _unit(r.get("unit"))
    if unit_target and u and U.dimension_of(u) and U.dimension_of(unit_target) == U.dimension_of(u) and u != unit_target:
        return U.from_si(U.to_si(float(v), u), unit_target)
    return float(v)


class _Readings:
    def __init__(self, doc: dict):
        self.doc = doc
        self.docs = {d["doc_id"]: d for d in doc.get("documents", [])}
        self.rev = doc.get("rev")
        self.by: dict[tuple[str, str, str], list[dict]] = {}
        for r in doc["readings"]:
            key = r["key"]
            if r["entity"] == "NOZZLE":
                key = _mark(key)
            self.by.setdefault((r["entity"], str(key), r["field"]), []).append(r)

    def keys(self, entity: str) -> list[str]:
        return sorted({k for (e, k, _f) in self.by if e == entity})

    def weight(self, r: dict, attribute: bool) -> tuple:
        order = ATTRIBUTE_ORDER if attribute else GEOMETRY_ORDER
        if r.get("method") == "HUMAN":
            w = order["HUMAN"]
        else:
            d = self.docs.get(r.get("doc_id"), {})
            w = order.get(d.get("doc_type"), 10)
            if d.get("doc_type") == "GA" and d.get("rev") is not None and self.rev is not None and d["rev"] != self.rev:
                w = 5  # GA de otra revisión: herencia, no fuente de esta
        return (-w, -(r.get("conf") or 0.0), r["rid"])


_NUM = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


def _raw_number(r: dict, conv=None) -> Any:
    """Número escrito en el texto crudo de una lectura sin ``value`` (p. ej. "106818 (HOLD)")."""
    m = _NUM.search(str(r.get("raw") or ""))
    if not m:
        return None
    rr = dict(r, value=float(m.group().replace(",", ".")))
    return conv(rr) if conv else rr["value"]


# Orientación por la posición de la marca en la planta (DRAWING PLAN-* del extractor). Medido sobre las 131
# boquillas de los 20 JSON reales que tienen las dos cosas: mediana 3,5°, el 80 % a menos de 10°. Es una estimación
# (la marca es un rótulo, no la boquilla): grado C, ±12° y aviso. Fuera de 0,15–1,6 radios de la planta no se usa.
PLAN_MIN_R, PLAN_MAX_R, PLAN_SPREAD, PLAN_MISMATCH_DEG, PLAN_SNAP = 0.15, 1.6, 12.0, 30.0, 5.0


def _plan_orientations(rd: "_Readings") -> dict[str, list[tuple[float, "Prov"]]]:
    """Orientación de cada marca por su posición en la planta. Una marca puede tener varias posiciones (el rótulo de
    la planta y el del alzado, si cae cerca de otra planta): se devuelven todas y quien las usa decide."""
    plans: dict[str, dict] = {}
    for (e, k, f), rows in rd.by.items():
        if e == "DRAWING" and k.startswith("PLAN") and rows:
            r = rows[0]
            plans.setdefault(k, {"rids": []})[f] = r.get("value") if r.get("value") is not None else r.get("text")
            plans[k]["rids"].append(r["rid"])
    out: dict[str, list[tuple[float, Prov]]] = {}
    for mk in rd.keys("NOZZLE"):
        xs, ys = rd.by.get(("NOZZLE", mk, "plan_x"), []), rd.by.get(("NOZZLE", mk, "plan_y"), [])
        for rx in xs:
            m = re.search(r"PLAN-[\w-]+", rx.get("note") or "")
            ry = next((y for y in ys if (y.get("note") or "") == (rx.get("note") or "")), None)
            pl = plans.get(m.group()) if m else None
            if ry is None or pl is None or any(pl.get(k) is None for k in ("plan_center_x", "plan_center_y",
                                                                           "plan_radius")):
                continue
            dx, dy = float(rx["value"]) - float(pl["plan_center_x"]), float(ry["value"]) - float(pl["plan_center_y"])
            rr = (dx * dx + dy * dy) ** 0.5 / max(float(pl["plan_radius"]), 1e-6)
            if not PLAN_MIN_R <= rr <= PLAN_MAX_R:
                continue
            import math
            a = math.degrees(math.atan2(dx, -dy))  # desde arriba de la página, horario (y de página hacia abajo)
            if str(pl.get("plan_sense") or "CW").upper() == "CCW":
                a = -a
            a = (a - float(pl.get("plan_zero_angle") or 0.0)) % 360
            a = round(a / PLAN_SNAP) * PLAN_SNAP % 360
            alert = any(x.get("data_alert") for x in (rx, ry))
            prov = Prov(rids=[rx["rid"], ry["rid"]] + pl["rids"], conf=0.55, data_alert=alert,
                        rule="GEO.THETA_FROM_PLAN_POSITION@1", grade="C", spread=PLAN_SPREAD,
                        note=f"{mk}: orientación estimada por la posición de su marca en la planta (≈{a:g}°, ±12°)")
            out.setdefault(mk, []).append((a, prov))
    return out


def _schedule(r: dict) -> str | None:
    """Schedule de una boquilla sin la palabra: «Sch.80», «SCH 80» y «80» son el mismo (antes eran un conflicto entre
    el GA y la hoja de datos). Un espesor («Thk. 26») no se toca: no es un número de schedule."""
    t = str(r.get("text") if r.get("text") is not None else r.get("value") or "").strip()
    if not t:
        return None
    m = re.fullmatch(r"(?:SCH(?:EDULE)?\.?\s*)?(\d{1,3}S?|XX?S|STD)", t, re.I)
    return m.group(1).upper() if m else t


def _ang(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


@dataclass
class Pick:
    value: Any
    prov: Prov


def _pick(rd: _Readings, entity: str, key: str, fld: str, conv=None, attribute: bool = False,
          tol: float = LEN_TOL) -> Pick | None:
    """Reconcilia las lecturas de un dato. ``conv(r)`` devuelve el valor ya normalizado de una lectura."""
    rs = rd.by.get((entity, key, fld))
    if not rs:
        return None
    rs = sorted(rs, key=lambda r: rd.weight(r, attribute))
    vals = [(r, (conv(r) if conv else (r.get("value") if r.get("value") is not None else r.get("text"))))
            for r in rs]
    with_value = [(r, v) for r, v in vals if r.get("state", "VALUE") == "VALUE" and v is not None]
    alert = any(r.get("data_alert") for r in rs)
    if not with_value:
        st = rs[0].get("state", "VALUE")
        if st in ("HOLD", "TBD"):  # cifra provisional escrita junto al HOLD: se usa, y queda marcada
            held = [(r, _raw_number(r, conv)) for r in rs if r.get("state") in ("HOLD", "TBD")]
            held = [(r, v) for r, v in held if v is not None]
            if held:
                r0, v0 = held[0]
                return Pick(v0, Prov(rids=[r["rid"] for r, v in held if v == v0], data_alert=alert,
                                     drawing_state=st, value_state="VALUE", conf=min(r0.get("conf") or 0.5, 0.6),
                                     raw=r0.get("raw"), rule="READ.PROVISIONAL_VALUE@1"))
        return Pick(None, Prov(rids=[r["rid"] for r in rs], data_alert=alert,
                               drawing_state=st if st in ("HOLD", "TBD") else None, value_state=st,
                               conf=rs[0].get("conf") or 0.5, raw=rs[0].get("raw")))
    win_r, win_v = with_value[0]

    def same(a, b) -> bool:
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return abs(float(a) - float(b)) <= tol
        na, nb = re.sub(r"[^A-Z0-9]", "", str(a).upper()), re.sub(r"[^A-Z0-9]", "", str(b).upper())
        return na == nb or (len(na) > 3 and len(nb) > 3 and (na in nb or nb in na))

    agree = [r["rid"] for r, v in with_value if same(v, win_v)]
    alts = []
    for r, v in with_value:
        if not same(v, win_v):
            for a in alts:
                if same(a["v"], v):
                    a["src"].append(r["rid"])
                    break
            else:
                alts.append({"v": v, "src": [r["rid"]], "conf": r.get("conf") or 0.5})
    return Pick(win_v, Prov(rids=agree, alts=alts, data_alert=alert, conf=win_r.get("conf") or 0.5,
                            raw=win_r.get("raw")))


# ---------------------------------------------------------------------------------------------------------------
def _source(rd: _Readings, prov: Prov) -> S.Source | None:
    rows = [r for rs in rd.by.values() for r in rs if r["rid"] in prov.rids]
    if not rows:
        return None
    r = rows[0]
    dtype = {"GA": "GA", "DATASHEET": "HDM", "ORIENTATION": "VESOR", "STRUCTURE": "ESTRUCTURA"}.get(
        rd.docs.get(r.get("doc_id"), {}).get("doc_type"), "OTHER")
    box = S.Box(x0=r["bbox"][0], y0=r["bbox"][1], x1=r["bbox"][2], y1=r["bbox"][3]) if r.get("bbox") else None
    refs = []
    if r.get("ref") and r.get("ref_type"):
        refs.append(S.EvidenceRef(ref_type=r["ref_type"], ref_id=r["ref"], page_id=r.get("page_id"),
                                  preproc_version=r.get("preproc_version"), box=box,
                                  row=r.get("row") if r["ref_type"] == "TABLE_CELL" else None,
                                  col=r.get("col") if r["ref_type"] == "TABLE_CELL" else None))
    return S.Source(doc=r["doc_id"], doc_type=S.DocType(dtype), boxes=[box] if box else [], text=r.get("raw"),
                    refs=refs)


_METHOD = {"PDF_TEXT": S.Method.VECTOR_TEXT, "DECODED_TEXT": S.Method.VECTOR_TEXT, "OCR": S.Method.OCR,
           "VISION": S.Method.VLM, "HUMAN": S.Method.MANUAL, "FILENAME": S.Method.VECTOR_TEXT}


class _Builder:
    def __init__(self, rd: _Readings):
        self.rd = rd
        self.prov: dict[str, Prov] = {}
        self.extras: dict[str, tuple[Any, Prov]] = {}
        self.issues: list[dict] = []

    def traced(self, cls, path: str, pick: Pick | None, unit: str | None = None, value: Any = None):
        if pick is None:
            return cls()
        v = pick.value if value is None else value
        self.prov[path] = pick.prov
        rows = [r for rs in self.rd.by.values() for r in rs if r["rid"] in pick.prov.rids]
        method = _METHOD.get(rows[0].get("method"), S.Method.VECTOR_TEXT) if rows else S.Method.VECTOR_TEXT
        if rows and rows[0].get("ref_type") == "TABLE_CELL" and method == S.Method.VECTOR_TEXT:
            method = S.Method.TABLE
        kw: dict[str, Any] = dict(confidence=float(pick.prov.conf), method=method, source=_source(self.rd, pick.prov),
                                  value_state=S.ValueState(pick.prov.value_state))
        if pick.prov.data_alert:
            kw["signals"] = {"data_alert": 1.0}
            kw["confidence"] = min(kw["confidence"], 0.6)  # regla de OCR: no garantizado → a revisar
        reasons = []
        if pick.prov.drawing_state:
            reasons.append(f"{pick.prov.drawing_state} en el plano")
        if pick.prov.rule:
            reasons.append(pick.prov.rule)
        if reasons:
            kw["reason"] = " · ".join(reasons)
        if pick.prov.alts:
            kw["conflicts"] = [S.Conflict(value=a["v"], unit=unit, source=_source(self.rd, Prov(rids=a["src"])))
                               for a in pick.prov.alts]
        if v is None:
            return cls(**kw)
        if issubclass(cls, S.Quantity):
            return cls(value=float(v), unit=unit, **kw)
        if cls is S.Integer:
            return cls(value=int(round(float(v))), **kw)
        if cls is S.Text:
            return cls(value=str(v), **kw)
        return cls(value=v, **kw)

    def extra(self, key: str, pick: Pick | None) -> None:
        if pick is not None:
            self.extras[key] = (pick.value, pick.prov)


def _drawing_text(rd: _Readings, fld: str) -> str:
    rs = [r for (e, k, f), rows in rd.by.items() if e == "DRAWING" and f == fld for r in rows]
    return " ".join(str(r.get("text") or r.get("raw") or "") for r in rs).upper()


def readings_to_em(doc: dict, equipment: dict | None = None) -> Resolved:
    """``equipment``: fila de equipment (maestro de equipos de la ingesta). Si trae ``support_type``, los
    soportes leídos de otro tipo se descartan con aviso (silletas de transporte, «weld leg» de una nota de soldadura)
    y, si no se lee ninguno, el tipo sale del maestro."""
    rd = _Readings(doc)
    b = _Builder(rd)
    # la clase del maestro de equipos (equipment) manda sobre la que vio el extractor: KP-T-710 es un tanque y
    # el extractor lo vio como COLUMN (lo modelaba con faldón)
    cls_name = (equipment or {}).get("equipment_class") or doc.get("class_seen") or ""
    etype = CLASS.get(cls_name, S.EquipmentType.VERTICAL_VESSEL if "VESSEL" in (doc.get("profile_id") or "")
                      else S.EquipmentType.STORAGE_TANK if "TANK" in (doc.get("profile_id") or "")
                      else S.EquipmentType.OTHER)
    horizontal = etype == S.EquipmentType.HORIZONTAL_VESSEL
    tank = etype == S.EquipmentType.STORAGE_TANK
    frame = {"axis": "HORIZONTAL" if horizontal else "VERTICAL", "origin": "SHELL_BASE" if tank else "TL_START",
             "tank": tank, "horizontal": horizontal}

    tag_pick = _pick(rd, "EQUIPMENT", "EQUIPMENT", "tag")
    m = S.EquipmentModel(tag=S.Text(value=(tag_pick.value if tag_pick else doc.get("tag")) or doc.get("tag"),
                                    confidence=1.0, method=S.Method.VECTOR_TEXT),
                         rev=str(doc.get("rev")),
                         equipment_type=S.EquipmentTypeField(value=etype, confidence=0.95, method=S.Method.VECTOR_TEXT))
    if tag_pick:
        b.prov["tag"] = tag_pick.prov
    m.documents = [S.DocumentRef(doc=d["doc_id"], doc_type=S.DocType({"GA": "GA", "DATASHEET": "HDM",
                                                                       "ORIENTATION": "VESOR",
                                                                       "STRUCTURE": "ESTRUCTURA"}
                                                                      .get(d.get("doc_type"), "OTHER")),
                                 rev=None if d.get("rev") is None else str(d["rev"]))
                   for d in doc.get("documents", [])]
    m.conventions.elevation_datum = S.ElevationDatumField(value=S.ElevationDatum.BTL, confidence=1.0,
                                                          method=S.Method.COMPUTED,
                                                          reason="el resolutor pasa todas las cotas a s del modelo")
    m.conventions.orientation_zero = S.Angle(value=0.0, unit="deg", confidence=1.0, method=S.Method.COMPUTED)
    m.conventions.orientation_clockwise = S.Flag(value=not horizontal, confidence=1.0, method=S.Method.COMPUTED,
                                                 reason="convención de compat.py para horizontales")
    m.conventions.projection_reference = S.ProjectionReferenceField(value=S.ProjectionReference.AXIS, confidence=1.0,
                                                                    method=S.Method.COMPUTED)
    m.conventions.head_projection_reference = S.ProjectionReferenceField(value=S.ProjectionReference.TANGENT_LINE,
                                                                         confidence=1.0, method=S.Method.COMPUTED)
    L = lambda path, p: b.traced(S.Length, path, p, "mm")  # noqa: E731
    mm_ = lambda r: _num(r, "mm")  # noqa: E731

    # ---------------------------------------------------------------- envolvente
    sec_keys = sorted((k for k in rd.keys("SHELL") if k.isdigit()), key=int)
    tl_pick = _pick(rd, "SHELL", "SHELL", "height" if tank else "tangent_length", mm_) or \
        _pick(rd, "SHELL", "SHELL", "tangent_length", mm_)
    id_pick = _pick(rd, "SHELL", "SHELL", "inner_diameter", mm_)
    sections = []
    for k in sec_keys:
        s0 = _pick(rd, "SHELL", k, "elevation_start", mm_)
        s1 = _pick(rd, "SHELL", k, "elevation_end", mm_)
        cone = (("SHELL", k, "inner_diameter_start") in rd.by)
        d0 = _pick(rd, "SHELL", k, "inner_diameter_start" if cone else "inner_diameter", mm_)
        d1 = _pick(rd, "SHELL", k, "inner_diameter_end", mm_) if cone else None
        t = _pick(rd, "SHELL", k, "thickness", mm_)
        sections.append((k, s0, s1, d0, d1, t, cone))
    if sections:
        first = sections[0]
        if id_pick is None:
            id_pick = first[3]
        m.shell.thickness = L("shell.thickness", first[5])
        if tl_pick is None and sections[-1][2] and sections[0][1] and sections[-1][2].value is not None:
            pass  # la TL-TL la deduce la regla GEOM.TL_FROM_SECTIONS
        if len(sections) > 1:
            for i, (k, s0, s1, d0, d1, t, cone) in enumerate(sections):
                ln = None
                if s0 and s1 and s0.value is not None and s1.value is not None:
                    ln = Pick(s1.value - s0.value, Prov(rids=s0.prov.rids + s1.prov.rids,
                                                        data_alert=s0.prov.data_alert or s1.prov.data_alert,
                                                        conf=min(s0.prov.conf, s1.prov.conf),
                                                        rule="GEO.SECTION_LENGTH@1"))
                pre = f"shell.sections[{i}]"
                m.shell.sections.append(S.ShellSection(
                    kind=S.Text(value="cone" if cone else "cylinder", confidence=1.0, method=S.Method.COMPUTED),
                    inside_diameter=L(f"{pre}.inside_diameter", d0), inside_diameter_top=L(f"{pre}.inside_diameter_top", d1),
                    thickness=L(f"{pre}.thickness", t), length=L(f"{pre}.length", ln)))
                b.extra(f"SHELL:{i + 1}.s0", s0)
                b.extra(f"SHELL:{i + 1}.s1", s1)
        elif sections[0][1] is not None or sections[0][2] is not None:
            b.extra("SHELL:1.s0", sections[0][1])
            b.extra("SHELL:1.s1", sections[0][2])
    m.shell.inside_diameter = L("shell.inside_diameter", id_pick)
    m.shell.tangent_length = L("shell.tangent_length", tl_pick)

    # ---------------------------------------------------------------- fondos
    def head(key: str, target: str):
        tp = _pick(rd, "HEAD", key, "type")
        if tp is None and not any(e == "HEAD" and k == key for (e, k, f) in rd.by):
            return
        ht = _match(HEAD_WORDS, tp.value if tp else None) if tp else None
        if ht == S.HeadType.CONICAL and key == "ROOF":
            ht = S.HeadType.CONE_ROOF
        tp2 = Pick(ht.value if ht else None, tp.prov) if tp else None
        h = S.Head(type=b.traced(S.HeadTypeField, f"{target}.type", tp2),
                   thickness=L(f"{target}.thickness", _pick(rd, "HEAD", key, "thickness", mm_)),
                   straight_flange=L(f"{target}.straight_flange", _pick(rd, "HEAD", key, "straight_flange", mm_)),
                   depth=L(f"{target}.depth", _pick(rd, "HEAD", key, "height", mm_)))
        setattr(m, target, h)

    if horizontal:
        head("START", "bottom_head")
        head("END", "top_head")
    elif tank:
        head("ROOF", "top_head")
    else:
        head("BOTTOM", "bottom_head")
        head("TOP", "top_head")

    # ---------------------------------------------------------------- soporte
    master = _match(SUPPORT_WORDS, str((equipment or {}).get("support_type") or "").replace("_", " "))
    sup_keys = []
    for k in rd.keys("SUPPORT"):
        txt = " ".join(str(r.get("raw") or r.get("value") or "") for (e, kk, _f), rows in rd.by.items()
                       if e == "SUPPORT" and kk == k for r in rows)
        ktype = _match(SUPPORT_WORDS, k) or _match(SUPPORT_WORDS, txt)
        why = ("no es el soporte del equipo: " + NOT_A_SUPPORT.search(txt).group(0)) if NOT_A_SUPPORT.search(txt) \
            else (f"el maestro de equipos dice {master.value}" if master is not None and ktype is not None
                  and ktype != master else None)
        if why:
            b.issues.append({"code": "VALIDATION_WARNING", "severity": "MINOR", "component": f"SUPPORT:{k}",
                             "param": None, "message": f"SUPPORT:{k} leído en «{txt[:60]}» se descarta ({why})"})
            continue
        sup_keys.append(k)
    stype = None
    for k in sup_keys:
        tp = _pick(rd, "SUPPORT", k, "type")
        stype = _match(SUPPORT_WORDS, k) or _match(SUPPORT_WORDS, tp.value if tp else "") or stype
        if stype:
            m.support.type = b.traced(S.SupportTypeField, "support.type", Pick(stype.value, tp.prov) if tp else
                                      Pick(stype.value, Prov(conf=0.8, rule="SUPPORT.TYPE_FROM_KEY@1")))
            break
    if stype is None and master is not None:
        stype = master
        m.support.type = S.SupportTypeField(value=master, confidence=0.9, method=S.Method.INFERRED,
                                            reason="SUPPORT.TYPE_FROM_EQUIPMENT_MASTER@1 (equipment)",
                                            inference=S.Inference(grade="B", rule_id="SUPPORT.TYPE_FROM_EQUIPMENT_MASTER@1",
                                                                  scope="equipment", source="equipment"))
        sup_keys += {S.SupportType.SKIRT: ["SKIRT"], S.SupportType.SADDLES: ["SADDLE-1", "SADDLE-2"],
                     S.SupportType.LEGS: ["LEGS"], S.SupportType.FLAT_BOTTOM: ["FLAT_BOTTOM"]}.get(master, [])
    if "SKIRT" in sup_keys:
        h = _pick(rd, "SUPPORT", "SKIRT", "height", mm_)
        if h is None:
            top, base = _pick(rd, "SUPPORT", "SKIRT", "elevation_top", mm_), _pick(rd, "SUPPORT", "SKIRT",
                                                                                  "elevation_base", mm_)
            if top and base and top.value is not None and base.value is not None:
                h = Pick(top.value - base.value, Prov(rids=top.prov.rids + base.prov.rids, conf=min(top.prov.conf,
                                                                                                     base.prov.conf),
                                                      rule="SUPPORT.SKIRT_HEIGHT_FROM_ELEVATIONS@1"))
        top_r = rd.by.get(("SUPPORT", "SKIRT", "elevation_top"), [])
        if top_r and (top_r[0].get("datum") or "BTL").upper() in ("BTL", "TL_START"):
            b.extra("SUPPORT:SKIRT.s_top", _pick(rd, "SUPPORT", "SKIRT", "elevation_top", mm_))
        t = _pick(rd, "SUPPORT", "SKIRT", "thickness", mm_)
        idk = _pick(rd, "SUPPORT", "SKIRT", "inner_diameter", mm_)
        od = None
        if idk and t and idk.value is not None and t.value is not None:
            od = Pick(idk.value + 2 * t.value, Prov(rids=idk.prov.rids + t.prov.rids, conf=min(idk.prov.conf, t.prov.conf),
                                                    rule="GEO.OD_FROM_ID@1", data_alert=idk.prov.data_alert))
        sk = S.Skirt(height=L("support.skirt.height", h), thickness=L("support.skirt.thickness", t),
                     outside_diameter=L("support.skirt.outside_diameter", od),
                     base_ring_od=L("support.skirt.base_ring_od", _pick(rd, "SUPPORT", "SKIRT",
                                                                        "base_ring_outer_diameter", mm_)),
                     base_ring_id=L("support.skirt.base_ring_id", _pick(rd, "SUPPORT", "SKIRT",
                                                                        "base_ring_inner_diameter", mm_)),
                     base_ring_thickness=L("support.skirt.base_ring_thickness", _pick(rd, "SUPPORT", "SKIRT",
                                                                                      "base_ring_thickness", mm_)),
                     bolt_circle=L("support.skirt.bolt_circle", _pick(rd, "SUPPORT", "SKIRT", "anchor_circle_diameter",
                                                                      mm_)),
                     bolt_count=b.traced(S.Integer, "support.skirt.bolt_count",
                                         _pick(rd, "SUPPORT", "SKIRT", "anchor_count")),
                     bolt_size=b.traced(S.Text, "support.skirt.bolt_size", _pick(rd, "SUPPORT", "SKIRT", "anchor_size")))
        m.support.skirt = sk
    if "LEGS" in sup_keys:
        m.support.legs = S.Legs(count=b.traced(S.Integer, "support.legs.count", _pick(rd, "SUPPORT", "LEGS", "count")),
                                height=L("support.legs.height", _pick(rd, "SUPPORT", "LEGS", "height", mm_)),
                                size=L("support.legs.size", _pick(rd, "SUPPORT", "LEGS", "width", mm_)))
    saddle_keys = sorted((k for k in sup_keys if k.startswith("SADDLE")), key=lambda k: int(re.sub(r"\D", "", k) or 0))
    if saddle_keys:
        sd = S.Saddles(count=S.Integer(value=len(saddle_keys), confidence=1.0, method=S.Method.COMPUTED))
        for i, k in enumerate(saddle_keys):
            sd.positions.append(L(f"support.saddles.positions[{i}]", _pick(rd, "SUPPORT", k, "position", mm_)))
            role = _pick(rd, "SUPPORT", k, "role")
            if role:
                rv = next((v for w, v in ROLE.items() if w in str(role.value).lower()), None)
                b.extra(f"SUPPORT:SADDLE-{i + 1}.role", Pick(rv, role.prov) if rv else None)
        k0 = saddle_keys[0]
        sd.axis_height = L("support.saddles.axis_height", _pick(rd, "SUPPORT", k0, "axis_height", mm_))
        sd.width = L("support.saddles.width", _pick(rd, "SUPPORT", k0, "width", mm_))
        sd.base_length = L("support.saddles.base_length", _pick(rd, "SUPPORT", k0, "base_plate_length", mm_))
        sd.contact_angle = b.traced(S.Angle, "support.saddles.contact_angle",
                                    _pick(rd, "SUPPORT", k0, "contact_angle", lambda r: _num(r, "deg")), "deg")
        m.support.saddles = sd
    if "FLAT_BOTTOM" in sup_keys:
        t = _pick(rd, "SUPPORT", "FLAT_BOTTOM", "thickness", mm_)
        m.bottom_head = S.Head(type=S.HeadTypeField(value=S.HeadType.FLAT, confidence=0.95, method=S.Method.COMPUTED,
                                                    reason="SUPPORT:FLAT_BOTTOM"),
                               thickness=L("bottom_head.thickness", t))

    # ---------------------------------------------------------------- convenciones del plano
    support_h = None
    sk = m.support.skirt
    if sk is not None and S.mm(sk.height) is not None:
        support_h = (S.mm(sk.height), "support.skirt.height")
    elif m.support.legs is not None and S.mm(m.support.legs.height) is not None:
        support_h = (S.mm(m.support.legs.height), "support.legs.height")
    tl_val = S.mm(m.shell.tangent_length)
    default_datum = "TL_IZQ" if horizontal else "FONDO_TANQUE" if tank else "BTL"
    conv_elev = _drawing_text(rd, "elevation_datum")

    def to_s(r: dict, seen: dict) -> float | None:
        v = _num(r, "mm")
        if v is None:
            return None
        d = (r.get("datum") or "").upper() or ("BASE_FALDON" if "BASE" in conv_elev else default_datum)
        if d in ("BTL", "TL_IZQ", "FONDO_TANQUE", "TL_START"):
            return v
        if d in ("BASE_FALDON", "BASE_PATAS", "BASE_SILLAS"):
            if support_h is None:
                b.issues.append({"code": "VALIDATION_WARNING", "severity": "MAJOR", "component": None, "param": None,
                                 "message": f"Cota {r['raw']} desde la base del soporte sin altura de soporte leída",
                                 "src": [r["rid"]]})
                return None
            return v - support_h[0]
        if d in ("TL_DER", "TTL") and tl_val is not None:
            return tl_val - v if d == "TL_DER" else tl_val + v
        if d.startswith("DESDE:"):
            ref = _mark(d.split(":", 1)[1])
            return None if ref not in seen else seen[ref] + v
        return v

    def to_theta(r: dict) -> float | None:
        v = _num(r, "deg")
        if v is None:
            return None
        d = (r.get("datum") or "").upper()
        if d in ("NORTE_ANTIHORARIO", "ARRIBA_HORARIO_DESDE_DER"):
            v = -v
        return round(v % 360.0, 6)

    # ---------------------------------------------------------------- boquillas
    marks = rd.keys("NOZZLE")
    plan_theta = _plan_orientations(rd)  # también en horizontales: la vista de orientación da el ángulo igual (30V07: 10/11)
    seen_s: dict[str, float] = {}
    shell_od = None
    if S.mm(m.shell.inside_diameter) is not None:
        shell_od = S.mm(m.shell.inside_diameter) + 2 * (S.mm(m.shell.thickness) or 0.0)
    for mk in marks:
        p = f"nozzles[{mk}]"
        size = _pick(rd, "NOZZLE", mk, "size", lambda r: _num(r, "in") if _unit(r.get("unit")) in ("in", None)
                     else _num(r, "mm"))
        size_unit = "in"
        rs_size = rd.by.get(("NOZZLE", mk, "size"), [])
        if rs_size and _unit(rs_size[0].get("unit")) == "mm":
            size_unit = "mm"
        rating = _pick(rd, "NOZZLE", mk, "rating", lambda r: r.get("value"))
        rsys = "ASME"
        if rd.by.get(("NOZZLE", mk, "rating")):
            raw = str(rd.by[("NOZZLE", mk, "rating")][0].get("raw") or "").upper()
            if "PN" in raw:
                rsys = "PN"
        elev_pick = _pick(rd, "NOZZLE", mk, "elevation", lambda r: to_s(r, seen_s))
        if elev_pick and elev_pick.value is not None:
            seen_s[mk] = elev_pick.value
            rs_e = rd.by.get(("NOZZLE", mk, "elevation"), [])
            if rs_e and (rs_e[0].get("datum") or default_datum) != default_datum:
                elev_pick.prov.rule = f"DATUM.{(rs_e[0].get('datum') or '').replace(':', '_')}_TO_{frame['origin']}@1"
        ro = _pick(rd, "NOZZLE", mk, "radial_offset", mm_)
        proj_rs = rd.by.get(("NOZZLE", mk, "projection"), [])
        proj_datum = (proj_rs[0].get("datum") or "EJE").upper() if proj_rs else "EJE"
        on_head = ro is not None or proj_datum in ("BTL", "TTL") or \
            (elev_pick is not None and elev_pick.value is not None and tl_val is not None and
             (elev_pick.value < 0 or elev_pick.value > tl_val) and not tank)
        proj_v = _num(proj_rs[0], "mm") if proj_rs and proj_rs[0].get("value") is not None else None
        proj_same = len({float(r["value"]) for r in proj_rs if r.get("value") is not None}) == 1
        if not on_head and horizontal and proj_datum == "EJE" and proj_v is not None and shell_od is not None and \
                proj_same and 0.9 * shell_od / 4 < proj_v < shell_od / 2 - 1.0 and \
                (elev_pick is None or elev_pick.value is None):
            # la cara de una boquilla de fondo queda fuera del fondo: desde la TL, más que su profundidad (≈ D/4)
            # horizontal, sin cota y con una proyección que no llega a la virola desde el eje: boquilla de fondo con
            # la proyección desde su TL (30V07: H1 700 y K5 665 con R = 950, en los fondos según la referencia). En
            # verticales no: ahí suele ser la proyección desde la virola (KW-C-0001), y lo resuelve em_to_b
            on_head = True
            b.issues.append({"code": "VALIDATION_WARNING", "severity": "MINOR", "component": f"NOZZLE:{mk}",
                             "param": None,
                             "message": f"{mk}: sin cota y con proyección {proj_v:g} mm menor que el radio "
                                        f"({shell_od / 2:g} mm): boquilla de fondo con la proyección desde su TL; "
                                        "el plano no dice en qué fondo, se pone en el de END: confirmar"})
        loc = S.NozzleLocation.SHELL
        if on_head:
            if tank:
                loc = S.NozzleLocation.ROOF
            else:
                low = (elev_pick is not None and elev_pick.value is not None and elev_pick.value < 0) or proj_datum == "BTL"
                loc = S.NozzleLocation.BOTTOM_HEAD if low else S.NozzleLocation.TOP_HEAD

        def proj_conv(r: dict) -> float | None:
            v = _num(r, "mm")
            if v is None:
                return None
            d = (r.get("datum") or "EJE").upper()
            if d == "OD_CARCASA" and shell_od is not None:
                return v + shell_od / 2
            return v

        proj = _pick(rd, "NOZZLE", mk, "projection", proj_conv)
        if proj and proj_datum == "OD_CARCASA":
            proj.prov.rule = "PROJ.OD_CARCASA_TO_AXIS@1"
        ft = _pick(rd, "NOZZLE", mk, "flange_type")
        if ft and ft.value is not None:
            ft = Pick(FLANGE.get(str(ft.value).upper().strip(), "OTHER"), ft.prov)
        fc = _pick(rd, "NOZZLE", mk, "facing")
        if fc and fc.value is not None:
            fc = Pick(FACING.get(str(fc.value).upper().strip(), "OTHER"), fc.prov)
        ori_pick = _pick(rd, "NOZZLE", mk, "orientation", to_theta, tol=ANG_TOL)
        pts = plan_theta.get(mk) or []
        if pts:
            if ori_pick is None or ori_pick.value is None:
                # sin ángulo escrito: la posición solo vale si todas las de la marca coinciden (si se contradicen, no se
                # sabe cuál es la de la planta y no se inventa)
                th, prov = pts[0]
                if all(_ang(t, th) <= PLAN_MISMATCH_DEG for t, _ in pts) and \
                        (ori_pick is None or ori_pick.prov.drawing_state is None):
                    ori_pick = Pick(th, prov)
            else:
                # con ángulo escrito: solo hay conflicto si ninguna posición dibujada lo respalda (antes se cogía la
                # primera, a veces la del rótulo del alzado: tres falsos conflictos de tres en columnas de planos reales)
                th, prov = min(pts, key=lambda tp: _ang(tp[0], ori_pick.value))
        if pts and ori_pick is not None and ori_pick.value is not None and ori_pick.prov is not prov:
            if _ang(ori_pick.value, th) > PLAN_MISMATCH_DEG:
                b.issues.append({"code": "VALIDATION_WARNING", "severity": "MAJOR", "component": f"NOZZLE:{mk}",
                                 "param": "theta",
                                 "message": f"{mk}: orientación leída {ori_pick.value:g}° no cuadra con su posición en la "
                                            f"planta (≈{th:g}°): revisar la lectura",
                                 "src": sorted(set(ori_pick.prov.rids + prov.rids)),
                                 "_question": f"{mk}: ¿orientación {ori_pick.value:g}° (escrita en el plano) o "
                                              f"≈{th:g}° (donde está dibujada en la planta)?",
                                 "_options": [{"label": f"{ori_pick.value:g}° (escrita)", "v": ori_pick.value,
                                               "src": ori_pick.prov.rids, "unit": "deg"},
                                              {"label": f"{th:g}° (posición en la planta)", "v": th,
                                               "src": prov.rids, "unit": "deg"}]})
        noz = S.Nozzle(mark=S.Text(value=mk, confidence=1.0, method=S.Method.VECTOR_TEXT),
                       size=b.traced(S.Quantity, f"{p}.size", size, size_unit),
                       size_system=S.Text(value="DN" if size_unit == "mm" else "NPS", confidence=1.0,
                                          method=S.Method.COMPUTED),
                       rating=b.traced(S.Integer, f"{p}.rating", rating),
                       rating_system=S.Text(value=rsys, confidence=1.0, method=S.Method.COMPUTED),
                       facing=b.traced(S.Text, f"{p}.facing", fc), flange_type=b.traced(S.Text, f"{p}.flange_type", ft),
                       schedule=b.traced(S.Text, f"{p}.schedule", _pick(rd, "NOZZLE", mk, "schedule", _schedule)),
                       service=b.traced(S.Text, f"{p}.service", _pick(rd, "NOZZLE", mk, "service")),
                       location=S.NozzleLocationField(value=loc, confidence=0.9, method=S.Method.COMPUTED),
                       direction=S.NozzleDirectionField(value=S.NozzleDirection.AXIAL if on_head
                                                        else S.NozzleDirection.RADIAL, confidence=0.9,
                                                        method=S.Method.COMPUTED),
                       elevation=L(f"{p}.elevation", elev_pick),
                       orientation=b.traced(S.Angle, f"{p}.orientation", ori_pick, "deg"),
                       projection=L(f"{p}.projection", proj),
                       radial_offset=L(f"{p}.radial_offset", ro))
        b.extra(f"NOZZLE:{mk}.offset", _pick(rd, "NOZZLE", mk, "lateral_offset", mm_))
        b.extra(f"NOZZLE:{mk}.neck_thickness", _pick(rd, "NOZZLE", mk, "neck_thickness", mm_))
        m.nozzles.append(noz)

    # ---------------------------------------------------------------- plataformas y escaleras
    # (no tienen sitio en EquipmentModel: van en extras y em_to_b las escribe como componentes de la capa B)
    seen_none: dict[str, float] = {}
    for kind in ("PLATFORM", "LADDER"):
        for k in rd.keys(kind):
            cid = f"{kind}:{k}"
            fields = {f for (e, kk, f) in rd.by if e == kind and kk == k}
            for f in sorted(fields):
                if f in ("elevation", "elevation_bottom", "elevation_top"):
                    conv = lambda r: to_s(r, seen_none)
                elif f.startswith("orientation"):
                    conv = to_theta
                elif f in ("type", "kind", "shape", "cage"):
                    conv = None
                else:
                    conv = lambda r: _num(r, "mm")
                b.extra(f"{cid}.{f}", _pick(rd, kind, k, f, conv))

    # ---------------------------------------------------------------- diseño y pesos
    def attr(fld: str, cls, unit_target: str | None, path: str):
        pk = _pick(rd, "DESIGN_DATA", "DESIGN", fld, (lambda r: _num(r, unit_target)) if unit_target else None,
                   attribute=True)
        if pk is None:
            return cls()
        u = unit_target or None
        return b.traced(cls, path, pk, u)

    d = m.design
    d.code = attr("code", S.Text, None, "design.code")
    if d.code.value is None:
        d.code = attr("design_code", S.Text, None, "design.code")
    d.design_pressure = attr("design_pressure", S.Pressure, "barg", "design.design_pressure")
    d.test_pressure = attr("test_pressure", S.Pressure, "barg", "design.test_pressure")
    d.operating_pressure = attr("operating_pressure", S.Pressure, "barg", "design.operating_pressure")
    d.design_temperature = attr("design_temperature", S.Temperature, "°C", "design.design_temperature")
    d.min_design_temperature = attr("min_design_temperature", S.Temperature, "°C", "design.min_design_temperature")
    d.corrosion_allowance = attr("corrosion_allowance", S.Length, "mm", "design.corrosion_allowance")
    d.material_shell = attr("material_shell", S.Text, None, "design.material_shell")
    d.fluid = attr("fluid", S.Text, None, "design.fluid")
    d.capacity = attr("capacity", S.Volume, "m3", "design.capacity")
    d.fluid_density = attr("fluid_density", S.Density, "kg/m3", "design.fluid_density")
    rng = _pick(rd, "DESIGN_DATA", "DESIGN", "design_temperature_range", attribute=True)
    if rng and rng.value is not None and d.design_temperature.value is None:
        nums = [float(x) for x in re.findall(r"[-+]?\d+(?:[.,]\d+)?", str(rng.value).replace(",", "."))]
        if len(nums) >= 2:
            lo, hi = min(nums), max(nums)
            d.min_design_temperature = b.traced(S.Temperature, "design.min_design_temperature",
                                                Pick(lo, Prov(rids=rng.prov.rids, conf=rng.prov.conf,
                                                              rule="UNIT.TEMP_RANGE_SPLIT@1")), "°C")
            d.design_temperature = b.traced(S.Temperature, "design.design_temperature",
                                            Pick(hi, Prov(rids=rng.prov.rids, conf=rng.prov.conf,
                                                          rule="UNIT.TEMP_RANGE_SPLIT@1")), "°C")
    b.extra("attributes.design.mawp", _pick(rd, "DESIGN_DATA", "DESIGN", "mawp", lambda r: _num(r, "barg"),
                                            attribute=True))
    for fld in ("empty", "operating", "test"):
        setattr(m.weights, fld, b.traced(S.Mass, f"weights.{fld}",
                                         _pick(rd, "WEIGHT", "WEIGHT", fld, lambda r: _num(r, "kg"), attribute=True),
                                         "kg"))
    for (e, k, f), rows in rd.by.items():
        if e == "DRAWING" and f in ("notes", "note", "general_notes"):
            pass
    notes = [(r["doc_id"], str(r.get("text") or r.get("raw") or "")) for (e, k, f), rows in rd.by.items()
             if e == "DRAWING" and f in ("notes", "note", "general_notes") for r in rows]
    return Resolved(model=m, prov=b.prov, extras=b.extras, issues=b.issues, frame=frame, notes=notes)

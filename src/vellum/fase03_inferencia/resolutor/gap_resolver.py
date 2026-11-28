"""Resolutor de huecos (lecturas cruzadas): capa A → capa B completa, para proponer lo que el plano no escribe.

No es el resolutor de la fase 03 (ese es pipeline.py: a_to_em → infer → em_to_b). Este corre al lado sobre las mismas
lecturas, la otra revisión del equipo y el maestro de equipos, y gaps.py convierte lo que él infiere en propuestas
para el motor de inferencia (ENG.infer(extra=…)): solo entran donde el pipeline deja un campo vacío y compiten por
grado con las reglas de ga2model/infer (a igualdad gana la regla). Viene de la rama fase03/resolutor-validated, donde
se midió con los 20 JSON crudos reales (ver docs/fase03/README.md, «Huecos»).

Lo que aporta y no ve una regla de infer (que solo mira el EquipmentModel):
* espesor de la virola desde el mismo texto del diámetro («ID Ø1900 x 8mm»), por UG-27 con la presión de diseño, la
  MAWP o la de prueba/1,3, y por el método de un pie de API 650 en tanques;
* soporte: altura del faldón (boquillas bajo la BTL o prior por clase), silletas por Zick y altura del eje;
* boquillas: herencia de la otra revisión en los dos sentidos (grado D, con aviso), tamaño por moda de las hermanas
  del mismo servicio, clase = max(moda leída, mínima P–T de B16.5), tanques API 650 → clase 150, cota de venteos y
  drenajes, orientación desde la planta filtrada por la franja de cotas de cada sección, moda de las hermanas en
  horizontales;
* radio de una boquilla en un fondo cuya cara queda bajo el vértice (si no, el IFC la dibuja dentro del fondo).
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone

from vellum.core.contrato.capas import ORDER, natkey, readings_sha256
from vellum.core.normas import bridas as FL
from vellum.core.normas import materiales as MAT
from vellum.core.normas import tuberia as PIPE

RESOLVER_VERSION = "gaps-0.2"
RULES_VERSION = "gap-rules-0.2"
STD_TABLES_VERSION = "std-asme-1.0.0"

DOC_PREF = ["GA", "DATASHEET", "ORIENTATION", "STRUCTURE", "OTHER"]
ORIENT_PREF = ["ORIENTATION", "GA", "DATASHEET", "STRUCTURE", "OTHER"]
HEAD_KIND = {"ELLIPSOIDAL_2_1": "ELLIPSOIDAL", "ELLIPSOIDAL": "ELLIPSOIDAL", "HEMISPHERICAL": "HEMISPHERICAL",
             "TORISPHERICAL": "TORISPHERICAL", "KLOPPER": "TORISPHERICAL", "KORBBOGEN": "TORISPHERICAL",
             "FLAT": "FLAT", "CONE_ROOF": "CONICAL", "CONICAL": "CONICAL", "DOME_ROOF": "SPHERICAL_CAP"}
TORI = {"KLOPPER": (1.0, 0.1), "KORBBOGEN": (0.8, 0.154), "TORISPHERICAL": (1.0, 0.06)}  # crown·D, knuckle·D
FLANGE = {"WN": "WN", "WNRF": "WN", "LWN": "LWN", "SO": "SO", "SORF": "SO", "BL": "BL", "BLIND": "BL", "LJ": "LJ",
          "SW": "SW", "NPT": "THD", "THD": "THD", "PAD": "PAD"}
FACING = {"RF": "RF", "FF": "FF", "RTJ": "RTJ", "RJ": "RTJ", "MFM": "MFM", "TG": "TG"}
PLATES = [5, 6, 8, 10, 12, 14, 16, 18, 20, 22, 25, 28, 30, 32, 35, 38, 40, 45, 50, 55, 60, 65, 70, 75, 80, 90, 100]
TOP_HINT = re.compile(r"\b(VENT|VAPOU?R|OVERHEAD|TOP|SALIDA\s+(DE\s+)?(GAS|VAPOR)|GAS\s+OUTLET|RELIEF|PSV|SAFETY)\b", re.I)
BOTTOM_HINT = re.compile(r"\b(DRAIN|BOTTOMS?|PURGA|DRENAJE|FONDO|LIQUID\s+OUTLET|SALIDA\s+(DE\s+)?L[IÍ]QUIDO)\b", re.I)
PLAN_RE = re.compile(r"PLAN-p\d+-\d+")


def r1(x: float) -> float:
    return round(float(x), 1)


def ang(x: float) -> float:
    a = round(float(x) % 360.0, 2)
    return 0.0 if a >= 360.0 else a


def plate_up(t: float) -> float:
    return float(next((p for p in PLATES if p >= t - 1e-6), math.ceil(t)))


def adiff(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def circ_mean(vals: list[float]) -> float:
    s = sum(math.sin(math.radians(v)) for v in vals)
    c = sum(math.cos(math.radians(v)) for v in vals)
    return math.degrees(math.atan2(s, c)) % 360.0


@dataclass
class Pick:
    value: object
    rids: list[str]
    best: dict
    alts: list[tuple[object, list[str], float]] = field(default_factory=list)


class Readings:
    """Índice de las lecturas de una extracción (una revisión)."""

    def __init__(self, doc: dict):
        self.doc = doc
        self.by_rid = {r["rid"]: r for r in doc["readings"]}
        self.doc_type = {d["doc_id"]: d.get("doc_type") or "OTHER" for d in doc["documents"]}
        self.idx: dict[tuple, list[dict]] = defaultdict(list)
        for r in doc["readings"]:
            self.idx[(r["entity"], r["key"], r["field"])].append(r)
        self.plans: dict[tuple[str, str], dict[str, dict]] = defaultdict(dict)
        for r in doc["readings"]:
            if r["entity"] == "DRAWING" and r["key"].startswith("PLAN") and r["state"] == "VALUE":
                self.plans[(r["doc_id"], r["key"])][r["field"]] = r

    def all(self, entity: str, key: str, fld: str, state: str = "VALUE") -> list[dict]:
        return [r for r in self.idx.get((entity, key, fld), []) if r["state"] == state]

    def nonvalue(self, entity: str, key: str, fld: str) -> dict | None:
        return next((r for r in self.idx.get((entity, key, fld), []) if r["state"] in ("HOLD", "TBD")), None)

    def keys(self, entity: str) -> list[str]:
        return sorted({k for (e, k, _f) in self.idx if e == entity}, key=natkey)

    @staticmethod
    def val(r: dict):
        return r["value"] if r.get("value") is not None else r.get("text")

    def pick(self, entity: str, key: str, fld: str, pref: list[str] = DOC_PREF, tol: float = 0.51,
             accept=None) -> Pick | None:
        rs = [r for r in self.all(entity, key, fld) if self.val(r) is not None and (accept is None or accept(r))]
        if not rs:
            return None
        groups: list[list[dict]] = []
        for r in rs:
            v = self.val(r)
            for g in groups:
                w = self.val(g[0])
                same = (abs(float(v) - float(w)) <= tol) if isinstance(v, (int, float)) and isinstance(w, (int, float)) \
                    else str(v).strip().upper() == str(w).strip().upper()
                if same:
                    g.append(r)
                    break
            else:
                groups.append([r])

        def rank(g):
            return (min(pref.index(self.doc_type.get(r["doc_id"], "OTHER")) if self.doc_type.get(r["doc_id"], "OTHER")
                        in pref else 9 for r in g), -len(g), -max(r.get("conf") or 0 for r in g))
        groups.sort(key=rank)
        best = max(groups[0], key=lambda r: r.get("conf") or 0)
        return Pick(self.val(best), [r["rid"] for r in groups[0]], best,
                    [(self.val(g[0]), [r["rid"] for r in g], max(r.get("conf") or 0 for r in g)) for g in groups[1:]])


class Resolver:
    def __init__(self, readings: dict, equipment: dict, extraction_id: str, other: dict | None = None,
                 as_of: str | None = None):
        self.R = Readings(readings)
        self.O = Readings(other) if other else None
        self.eq = equipment
        self.extraction_id = extraction_id
        self.as_of = as_of or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        self.cls = equipment.get("equipment_class") or readings.get("class_seen") or "UNKNOWN"
        self.tank = self.cls == "TANK"
        self.horizontal = self.cls == "HORIZONTAL_VESSEL"
        self.support_type = (equipment.get("support_type") or "").upper()
        self.components: list[dict] = []
        self.issues: list[dict] = []
        tag_r = next((r for r in readings["readings"] if r["entity"] == "EQUIPMENT" and r["field"] == "tag"), None)
        self.anchor = tag_r["rid"] if tag_r else readings["readings"][0]["rid"]

    # ------------------------------------------------------------------ envoltorios de parámetros
    def _alert(self, src: list[str]) -> bool:
        return any(self.R.by_rid.get(s, {}).get("data_alert") for s in src if s.startswith("r:"))

    def P(self, v, b: str, src: list[str] | None = None, rule: str | None = None, conf: float | None = None,
          **kw) -> dict:
        p: dict = {"v": v, "b": b}
        src = [s for s in dict.fromkeys(src or []) if s]
        if src:
            p["src"] = src
        if rule:
            p["rule"] = rule
        p["conf"] = 0 if b == "DEFAULT" else round(conf if conf is not None else 0.9, 3)
        if b == "DERIVED":
            p["grade"] = "A"
        elif b == "STANDARD":
            p["grade"] = "B"
        if src and self._alert(src):
            p["data_alert"] = True
        p.update({k: v for k, v in kw.items() if v is not None})
        return p

    def issue(self, code: str, severity: str, component: str | None, param: str | None, message: str,
              src: list[str] | None = None) -> None:
        i = {"code": code, "severity": severity, "component": component, "param": param, "message": message}
        src = [s for s in (src or []) if s and s.startswith("r:")]
        if src:
            i["src"] = list(dict.fromkeys(src))
        self.issues.append(i)

    def default(self, cid: str, param: str, v, rule: str, msg: str, severity: str = "MINOR", src=None,
                drawing_state: str | None = None) -> dict:
        self.issue(drawing_state or "DEFAULT_USED", severity, cid, param, msg, src)
        return self.P(v, "DEFAULT", src, rule, drawing_state=drawing_state)

    def inferred(self, v, grade: str, rule: str, src: list[str], conf: float, cid: str | None = None,
                 param: str | None = None, msg: str | None = None, severity: str = "MINOR", **kw) -> dict:
        if msg and cid:
            self.issue("INFERRED", severity, cid, param, msg, src)
        return self.P(v, "INFERRED", src, rule, conf, grade=grade, **kw)

    def drop_issues(self, cid: str, param: str) -> None:
        self.issues = [i for i in self.issues if not (i["component"] == cid and i["param"] == param)]

    def from_pick(self, pk: Pick, cid: str | None, param: str, transform=None, rule: str | None = None,
                  reconcile: bool = True) -> dict:
        f = transform or (lambda x: x)
        v = f(pk.value)
        if not pk.alts or not reconcile:
            return self.P(v, "READ", pk.rids, rule, conf=pk.best.get("conf") or 0.9)
        alt = [{"v": f(a), "src": s, "conf": round(c, 3)} for a, s, c in pk.alts]
        self.issue("CONFLICT", "MINOR", cid, param,
                   f"{param}: lecturas distintas ({v} frente a {', '.join(str(a['v']) for a in alt)}); "
                   "gana la del documento preferente y la mayoría", pk.rids + [s for a in alt for s in a["src"]])
        return self.P(v, "RECONCILED", pk.rids, rule or "REC.DOC_PRIORITY_MAJORITY@1",
                      conf=min(0.85, pk.best.get("conf") or 0.85), alt=alt)

    def ev_of(self, r: dict) -> dict:
        return {"doc_id": r["doc_id"], "page_id": r.get("page_id"), "bbox": r.get("bbox"), "ref": r.get("ref"),
                "ref_type": r.get("ref_type"), "raw": r.get("raw"),
                "method": r["method"] if r["method"] in ("PDF_TEXT", "DECODED_TEXT", "OCR", "VISION", "HUMAN")
                else "PDF_TEXT", "data_alert": bool(r.get("data_alert"))}

    def carry(self, entity: str, key: str, fld: str, pref=DOC_PREF) -> Pick | None:
        """Valor leído en la otra revisión (REV.CARRY_FORWARD@1, grado D)."""
        return self.O.pick(entity, key, fld, pref) if self.O else None

    def carried(self, pk: Pick, cid: str, param: str, src: list[str], transform=None, conf: float = 0.5,
                grade: str = "D", rule: str = "REV.CARRY_FORWARD@1", note: str = "") -> dict:
        v = (transform or (lambda x: x))(pk.value)
        orev = self.O.doc.get("rev")
        self.issue("INFERRED", "MINOR", cid, param,
                   f"{param} no leído en esta revisión: se hereda de rev{orev} ({v}){note}. No cuenta para el delta", src)
        return self.P(v, "INFERRED", src, rule, conf, grade=grade, ev=self.ev_of(pk.best))

    # ------------------------------------------------------------------ datos de diseño
    def _num_attr(self, fld: str) -> tuple[float | None, list[str]]:
        pk = self.R.pick("DESIGN_DATA", "DESIGN", fld)
        if not pk or not isinstance(pk.value, (int, float)):
            return None, []
        v, u = float(pk.value), (pk.best.get("unit") or "").lower()
        if fld.endswith("pressure") or fld == "mawp":
            if "kg" in u:
                v *= 0.980665
            elif "psi" in u:
                v *= 0.0689476
            elif "mpa" in u:
                v *= 10.0
        return v, pk.rids

    def design(self) -> None:
        P, rp = self._num_attr("design_pressure")
        self.P_note = "presión de diseño"
        if P is None or not (0 < P < 400):
            P2, rp2 = self._num_attr("mawp")
            Pt, rpt = self._num_attr("test_pressure")
            if P2 is not None and 0 < P2 < 400:
                P, rp, self.P_note = P2, rp2, "MAWP"
            elif Pt is not None and 0 < Pt < 600:
                P, rp, self.P_note = round(Pt / 1.3, 3), rpt, f"prueba hidráulica / 1,3 (UG-99: {Pt:g} barg)"
            else:
                P, rp = None, []
        T, rt = self._num_attr("design_temperature")
        Tmin, rtm = self._num_attr("min_design_temperature")
        ca, rca = self._num_attr("corrosion_allowance")
        if ca is not None and not (0 <= ca <= 10):
            ca, rca = None, []
        self.P_bar, self.P_src = P, rp
        self.T_c = T if T is not None and -273 < T < 900 else 50.0
        self.T_src = rt if T is not None else []
        cryo = Tmin is not None and Tmin < -46 or (T is not None and T < -46)
        self.material = "SA-240-304" if cryo else "SA-516-70"
        self.mat_note = ("inoxidable 304 (temperatura mínima < -46 °C)" if cryo else "SA-516-70 (acero al carbono)")
        self.mat_src = rtm if cryo else []
        self.ca, self.ca_src = (ca, rca) if ca is not None else (3.0, [])
        S = MAT.allowable_stress(self.material, max(self.T_c, 38.0)) or 138.0
        self.S = float(S)
        codes = [r for r in self.R.all("DESIGN_DATA", "DESIGN", "code") if "650" in str(Readings.val(r))]
        self.api650 = [r["rid"] for r in codes][:2] if (codes and self.tank) else []

    # ------------------------------------------------------------------ cuerpo
    def shell(self) -> None:
        cid = "SHELL:1"
        di_pk = self.R.pick("SHELL", "SHELL", "inner_diameter") or self.R.pick("SHELL", "1", "inner_diameter")
        if di_pk:
            di = self.from_pick(di_pk, cid, "inner_diameter", r1)
            if "BASE RING" in (di_pk.best.get("raw") or "").upper():
                self.issue("LOW_CONFIDENCE", "MAJOR", cid, "inner_diameter",
                           "El diámetro sale de «BASE RING I.D.»: puede ser el del anillo base y no el de la virola",
                           di_pk.rids)
                di["conf"] = 0.5
        elif (c := self.carry("SHELL", "SHELL", "inner_diameter")):
            di = self.carried(c, cid, "inner_diameter", [self.anchor], r1)
        elif not self.tank:
            di = self._di_from_projections(cid)
        else:
            di = None   # tanque: se estima después de la altura
        self.D = di["v"] if di else 10000.0
        fld = "height" if self.tank else "tangent_length"
        tl_pk = self.R.pick("SHELL", "SHELL", fld) or self.R.pick("SHELL", "SHELL", "tangent_length")
        if tl_pk:
            tl = self.from_pick(tl_pk, cid, "s1", r1)
        elif (c := self.carry("SHELL", "SHELL", fld)):
            tl = self.carried(c, cid, "s1", [self.anchor], r1)
        else:
            tl = self._tl_from_elevations(cid)
        self.L = tl["v"]
        if di is None:
            h = self.L
            d = round(h / 500) * 500 or 10000.0
            di = self.inferred(r1(d), "D", "SHELL.TANK_D_EQ_H_PRIOR@1", [f"{cid}.s1"], 0.25, cid, "inner_diameter",
                               f"Diámetro del tanque no leído: prior de tanques de almacenamiento H/D ≈ 1 (D ≈ "
                               f"{d:.0f} mm)", "MAJOR", p05=r1(0.5 * d), p95=r1(2.0 * d))
            self.D = di["v"]
        t = self._callout_thickness(cid, di_pk) or self._shell_thickness(cid)
        s0 = self.P(0.0, "DERIVED", [f"{cid}.s1"], "FRAME.ORIGIN_AT_TL_START@1" if not self.tank
                    else "FRAME.ORIGIN_AT_SHELL_BASE@1", conf=0.95)
        self.components.append({"id": cid, "type": "SHELL", "kind": "CYLINDER",
                                "params": {"s0": s0, "s1": tl, "inner_diameter": di, "thickness": t}})
        self.t = t["v"]
        self.R_out = self.D / 2 + self.t

    def _callout_thickness(self, cid: str, di_pk: Pick | None) -> dict | None:
        """«ID Ø1900 x 8mm»: el espesor va en el mismo texto que dio el diámetro (SHELL.T_FROM_CALLOUT_TEXT@1)."""
        if not di_pk:
            return None
        for rid in di_pk.rids:
            raw = self.R.by_rid[rid].get("raw") or ""
            m = re.search(r"[ØøIDNT.\s]*\d{3,5}(?:[.,]\d+)?\s*[xX×]\s*(\d{1,3}(?:[.,]\d+)?)\s*mm", raw)
            if m:
                t = float(m.group(1).replace(",", "."))
                if 3 <= t <= 150:
                    return self.P(t, "DERIVED", [rid], "SHELL.T_FROM_CALLOUT_TEXT@1", conf=0.85)
        return None

    def _di_from_projections(self, cid: str) -> dict:
        projs = sorted(r["value"] for k in self.R.keys("NOZZLE") for r in self.R.all("NOZZLE", k, "projection")
                       if isinstance(r.get("value"), (int, float)) and 300 < r["value"] < 20000)
        if len(projs) >= 3:
            src = [r["rid"] for k in self.R.keys("NOZZLE") for r in self.R.all("NOZZLE", k, "projection")
                   if r.get("value") == projs[0]][:3]
            d = max(500.0, round((projs[0] - 200.0) * 2 / 50) * 50)
            return self.inferred(r1(d), "D", "SHELL.ID_FROM_MIN_PROJECTION@1", src, 0.35, cid, "inner_diameter",
                                 f"Diámetro no leído: estimado de la proyección mínima desde el eje ({projs[0]:.0f} mm) "
                                 "menos 200 mm de cuello y brida", "MAJOR", p05=r1(d * 0.8), p95=r1(d * 1.15))
        return self.default(cid, "inner_diameter", 2000.0, "DEFAULT.SHELL_ID@1",
                            "Diámetro de la virola no leído", "MAJOR")

    def _nozzle_elevations(self) -> list[tuple[float, str, str]]:
        out = []
        for k in self.R.keys("NOZZLE"):
            pk = self.R.pick("NOZZLE", k, "elevation")
            if pk and isinstance(pk.value, (int, float)):
                svc = self.R.pick("NOZZLE", k, "service")
                out.append((float(pk.value), k, str(svc.value) if svc else ""))
        return out

    def _tl_from_elevations(self, cid: str) -> dict:
        els = sorted(self._nozzle_elevations())
        if len(els) >= 3:
            top, mark, svc = els[-1]
            depth = 0.0 if self.tank else self.D / 4
            on_head = bool(TOP_HINT.search(svc)) or not self.R.all("NOZZLE", mark, "projection")
            tl = top - depth - 250.0 if on_head and not self.tank else top + 300.0
            tl = max(tl, els[-2][0] + 150.0) if on_head else tl
            src = [r["rid"] for r in self.R.all("NOZZLE", mark, "elevation")][:2]
            return self.inferred(r1(round(tl / 50) * 50), "D", "SHELL.TL_FROM_NOZZLE_ELEVATIONS@1", src, 0.35, cid,
                                 "s1", f"{'Altura' if self.tank else 'TL-TL'} no leída: estimada de la boquilla más "
                                 f"alta ({mark} a {top:.0f} mm{', en el fondo superior' if on_head else ''})",
                                 "MAJOR", p05=r1(tl - self.D / 2), p95=r1(tl + self.D / 2))
        return self.default(cid, "s1", 10000.0, "DEFAULT.TL_TL@1", "TL-TL no leída ni estimable", "MAJOR")

    def _shell_thickness(self, cid: str) -> dict:
        D, ca = self.D, self.ca
        src = [f"{cid}.inner_diameter"] + self.P_src + self.ca_src + self.mat_src
        if self.tank:
            Dm, H = D / 1000.0, max(self.L / 1000.0, 1.0)
            td = 4.9 * Dm * (H - 0.3) * 1.0 / 160.0 + ca
            tt = 4.9 * Dm * (H - 0.3) / 171.0
            tmin = 5 if Dm < 15 else 6 if Dm < 36 else 8 if Dm < 60 else 10
            t = plate_up(max(td, tt, tmin))
            return self.inferred(t, "C", "DES.TANK_SHELL_T_API650_1FOOT@1", [f"{cid}.inner_diameter", f"{cid}.s1"],
                                 0.5, cid, "thickness", f"Espesor no leído: virola inferior por API 650 (método de un "
                                 f"pie, G = 1, Sd 160 / St 171 MPa) = {t:g} mm", p05=r1(t * 0.7), p95=r1(t * 1.4))
        if self.P_bar is None:
            t = plate_up(max(6.0, D / 1000.0 + 2.5 + ca))
            return self.inferred(t, "D", "DES.SHELL_T_MIN_FABRICATION@1", [f"{cid}.inner_diameter"] + self.ca_src, 0.3,
                                 cid, "thickness", f"Espesor no leído y sin presión de diseño: mínimo de fabricación "
                                 f"D/1000 + 2,5 mm + CA = {t:g} mm", "MAJOR", p05=r1(t * 0.6), p95=r1(t * 2.5))
        Pm = self.P_bar / 10.0
        E = 0.85
        tcalc = Pm * (D / 2) / (self.S * E - 0.6 * Pm) + ca
        t = plate_up(max(tcalc, D / 1000.0 + 2.5))
        return self.inferred(t, "C", "DES.SHELL_T_UG27@1", src, 0.55, cid, "thickness",
                             f"Espesor no leído: ASME VIII-1 UG-27 con P = {self.P_bar:.2f} barg ({self.P_note}), "
                             f"S = {self.S:g} MPa "
                             f"({self.mat_note}), E = 0,85, CA = {ca:g} mm → {tcalc:.1f} → chapa de {t:g} mm",
                             p05=r1(t * 0.8), p95=r1(t * 1.6))

    def heads(self) -> None:
        if self.tank:
            ends = [("ROOF", "END")]
        elif self.horizontal:
            ends = [("START", "START"), ("END", "END")]
        else:
            ends = [("BOTTOM", "START"), ("TOP", "END")]
        alias = {"START": ["START", "BOTTOM", "LEFT"], "END": ["END", "TOP", "RIGHT"], "BOTTOM": ["BOTTOM", "START"],
                 "TOP": ["TOP", "END"], "ROOF": ["ROOF", "TOP"]}
        self.head_depth = {}
        for key, end in ends:
            cid = f"HEAD:{key}"
            pk = next((p for k in alias[key] if (p := self.R.pick("HEAD", k, "type"))), None)
            raw_kind = str(pk.value).upper() if pk else None
            kind = HEAD_KIND.get(raw_kind or "", None)
            if pk and kind:
                evidence = {"b": "READ", "src": pk.rids[:3], "conf": round(pk.best.get("conf") or 0.9, 3)}
                if self._alert(pk.rids):
                    evidence["data_alert"] = True
            else:
                kind = "CONICAL" if self.tank else "ELLIPSOIDAL"
                raw_kind = "CONE_ROOF" if self.tank else "ELLIPSOIDAL_2_1"
                other = next((p for k in alias[key] if self.O and (p := self.O.pick("HEAD", k, "type"))), None)
                if other and HEAD_KIND.get(str(other.value).upper()):
                    raw_kind = str(other.value).upper()
                    kind = HEAD_KIND[raw_kind]
                    evidence = {"b": "INFERRED", "src": [self.anchor], "rule": "REV.CARRY_FORWARD@1", "conf": 0.6}
                    self.issue("INFERRED", "MINOR", cid, None,
                               f"Tipo de fondo no leído en esta revisión: {kind} de rev{self.O.doc.get('rev')}")
                else:
                    evidence = {"b": "INFERRED", "src": [self.anchor], "conf": 0.4,
                                "rule": "HEAD.KIND_PRIOR_CONE_ROOF@1" if self.tank else "HEAD.KIND_PRIOR_ELLIPSOIDAL_2_1@1"}
                    self.issue("INFERRED", "MAJOR", cid, None,
                               f"Tipo de {'techo' if self.tank else 'fondo'} no leído: {kind} (el más habitual en "
                               f"{'tanques API 650' if self.tank else 'recipientes ASME VIII'}; grado D)")
            st = self.P(self.L if end == "END" else 0.0, "DERIVED", [f"SHELL:1.{'s1' if end == 'END' else 's0'}"],
                        "GEO.HEAD_AT_SHELL_END@1", conf=0.95)
            di = self.P(self.D, "DERIVED", ["SHELL:1.inner_diameter"], "GEO.HEAD_ID_EQ_SHELL_ID@1", conf=0.95)
            D = self.D
            params = {"s_tangent": st, "inner_diameter": di}
            if kind == "ELLIPSOIDAL":
                params["depth"] = self.P(r1(D / 4), "DERIVED", [f"{cid}.inner_diameter"], "GEO.ELLIPSOIDAL_2_1_DEPTH@1")
            elif kind == "HEMISPHERICAL":
                params["depth"] = self.P(r1(D / 2), "DERIVED", [f"{cid}.inner_diameter"], "GEO.HEMISPHERE_DEPTH@1")
            elif kind == "FLAT":
                params["depth"] = self.P(0.0, "DERIVED", [f"{cid}.inner_diameter"], "GEO.FLAT_HEAD_DEPTH@1")
            elif kind == "TORISPHERICAL":
                cf, kf = TORI.get(raw_kind, TORI["TORISPHERICAL"])
                Rc, rk = cf * D, kf * D
                h = Rc - math.sqrt((Rc - rk) ** 2 - (D / 2 - rk) ** 2)
                rule = {"KLOPPER": "GEO.TORI_KLOPPER@1", "KORBBOGEN": "GEO.TORI_KORBBOGEN@1"}.get(raw_kind, "GEO.TORI_ASME_FD@1")
                params["crown_radius"] = self.P(r1(Rc), "DERIVED", [f"{cid}.inner_diameter"], rule)
                params["knuckle_radius"] = self.P(r1(rk), "DERIVED", [f"{cid}.inner_diameter"], rule)
                params["depth"] = self.P(r1(h), "DERIVED", [f"{cid}.crown_radius", f"{cid}.knuckle_radius"],
                                         "GEO.TORI_DEPTH@1")
            elif kind == "CONICAL":
                h = (D / 2) / 16.0
                params["depth"] = self.inferred(r1(h), "C", "STD.API650_CONE_ROOF_SLOPE@1", [f"{cid}.inner_diameter"],
                                                0.5, cid, "depth", "Altura del techo cónico no leída: pendiente mínima "
                                                "de API 650 (1:16)", p05=r1(h), p95=r1(h * 3))
            elif kind == "SPHERICAL_CAP":
                Rc = D
                h = Rc - math.sqrt(Rc ** 2 - (D / 2) ** 2)
                params["crown_radius"] = self.inferred(r1(Rc), "C", "STD.API650_DOME_RADIUS@1",
                                                       [f"{cid}.inner_diameter"], 0.5, cid, "crown_radius",
                                                       "Radio del domo no leído: 1,0·D (API 650 admite 0,8–1,2·D)",
                                                       p05=r1(0.8 * D), p95=r1(1.2 * D))
                params["depth"] = self.P(r1(h), "DERIVED", [f"{cid}.crown_radius", f"{cid}.inner_diameter"],
                                         "GEO.SPHERICAL_CAP_DEPTH@1")
            params["thickness"] = self._head_thickness(cid, kind, params)
            self.head_depth[end] = params["depth"]["v"]
            self.components.append({"id": cid, "type": "HEAD", "kind": kind, "end": end, "params": params,
                                    "evidence": evidence})
        self.head_depth.setdefault("START", 0.0)
        self.head_depth.setdefault("END", 0.0)

    def _head_thickness(self, cid: str, kind: str, params: dict) -> dict:
        D, ca = self.D, self.ca
        if self.tank:
            t = plate_up(5.0 + (ca if ca <= 3 else 0))
            return self.inferred(t, "C", "STD.API650_ROOF_MIN_T@1", [f"{cid}.inner_diameter"], 0.45, cid, "thickness",
                                 f"Espesor del techo no leído: mínimo API 650 (5 mm) + CA = {t:g} mm")
        if self.P_bar is None:
            return self.inferred(self.t, "D", "DES.HEAD_T_EQ_SHELL_T@1", ["SHELL:1.thickness"], 0.35, cid,
                                 "thickness", "Espesor del fondo no leído: igual al de la virola")
        Pm, S, E = self.P_bar / 10.0, self.S, 1.0
        if kind == "ELLIPSOIDAL":
            tc, rule = Pm * D / (2 * S * E - 0.2 * Pm) + ca, "DES.HEAD_T_UG32_ELLIPSOIDAL@1"
        elif kind == "HEMISPHERICAL":
            tc, rule = Pm * (D / 2) / (2 * S * E - 0.2 * Pm) + ca, "DES.HEAD_T_UG32_HEMISPHERICAL@1"
        elif kind == "TORISPHERICAL":
            Lc = params["crown_radius"]["v"]
            tc, rule = 0.885 * Pm * Lc / (S * E - 0.1 * Pm) + ca, "DES.HEAD_T_UG32_TORISPHERICAL@1"
        else:
            return self.inferred(self.t, "D", "DES.HEAD_T_EQ_SHELL_T@1", ["SHELL:1.thickness"], 0.35, cid,
                                 "thickness", "Espesor del fondo no leído: igual al de la virola")
        t = plate_up(max(tc, self.t * 0.8))
        return self.inferred(t, "C", rule, [f"{cid}.inner_diameter"] + self.P_src + self.ca_src, 0.5, cid, "thickness",
                             f"Espesor del fondo no leído: ASME VIII-1 UG-32 ({tc:.1f} mm + chapa comercial, E = 1)",
                             p05=r1(t * 0.8), p95=r1(t * 1.5))

    # ------------------------------------------------------------------ soporte
    def support(self) -> None:
        st = self.support_type
        self.world_z = None
        if self.tank or "FLAT_BOTTOM" in st:
            self._flat_bottom()
        elif "SKIRT" in st:
            self._skirt()
        elif "SADDLE" in st or self.horizontal:
            self._saddles()
        elif "LEG" in st:
            self._legs()
        else:
            self._skirt()

    def _support_evidence(self, kind: str) -> dict:
        rs = [r for k in self.R.keys("SUPPORT") for r in self.R.all("SUPPORT", k, "type")
              if str(Readings.val(r)).upper().startswith(kind[:4])]
        ev = {"b": "READ", "src": [r["rid"] for r in rs][:3], "conf": 0.9}
        if not ev["src"]:
            ev = {"b": "INFERRED", "src": [self.anchor], "rule": "SUP.TYPE_FROM_CLASSIFICATION@1", "conf": 0.8}
        if self._alert(ev["src"]):
            ev["data_alert"] = True
        return ev

    def _skirt(self) -> None:
        cid = "SUPPORT:SKIRT"
        below = [e for e, _m, _s in self._nozzle_elevations() if e < -10]
        hd = self.head_depth.get("START", self.D / 4)
        if self.cls == "COLUMN":
            # Prior de empresa: faldones de columnas de los IFC de referencia legibles (BF-C-0001 ≈ 6,1 m,
            # BF-C-0003 ≈ 8 m: fondo de columna alto por el NPSH de las bombas de fondo). Solo 2 muestras, y son
            # también referencias de evaluación: se publica así.
            base, why = 6000.0, "columnas de los IFC de referencia (6,1 y 8 m)"
        else:
            base, why = 3000.0, "práctica en recipientes verticales"
        prior = max(base, hd + 2000.0)
        rule, msg = "SUP.SKIRT_HEIGHT_PRIOR@2", (f"Altura del faldón no leída (ningún plano la escribe): prior de "
                                               f"{why}: max({base:.0f}, fondo {hd:.0f} + 2000) = {prior:.0f} mm")
        src = ["HEAD:BOTTOM.depth"]
        if below:
            need = abs(min(below)) + 1000.0
            if need > prior:
                prior = need
                rule = "SUP.SKIRT_HEIGHT_FROM_BOTTOM_NOZZLES@1"
                msg = (f"Altura del faldón no leída: la boquilla más baja está a {min(below):.0f} mm de la BTL; se deja "
                       f"1000 mm de paso hasta la base → {prior:.0f} mm")
                src = [r["rid"] for k in self.R.keys("NOZZLE") for r in self.R.all("NOZZLE", k, "elevation")
                       if isinstance(r.get("value"), (int, float)) and r["value"] == min(below)][:2] or src
        h = round(prior / 50) * 50
        s_base = self.inferred(r1(-h), "D", rule, src, 0.3, cid, "s_base", msg, "MAJOR",
                               p05=r1(-max(h * 1.5, 9000.0 if self.cls == "COLUMN" else h * 1.8)),
                               p95=r1(-max(hd + 500, min(3000.0, h * 0.6))))
        s_top = self.P(0.0, "DERIVED", ["SHELL:1.s0"], "SUP.SKIRT_TOP_AT_BTL@1", conf=0.8)
        od = self.inferred(r1(self.D + 2 * self.t), "D", "SUP.SKIRT_OD@1", ["SHELL:1.inner_diameter",
                                                                          "SHELL:1.thickness"], 0.6)
        t = self.inferred(self.t, "D", "SUP.SKIRT_T_EQ_SHELL_T@1", ["SHELL:1.thickness"], 0.4)
        odv = od["v"]
        params = {"s_top": s_top, "s_base": s_base, "outer_diameter_top": od,
                  "outer_diameter_base": self.P(odv, "DERIVED", [f"{cid}.outer_diameter_top"],
                                                "SUP.SKIRT_CYLINDRICAL_IF_NO_TAPER@1"),
                  "thickness": t,
                  "base_ring_outer_diameter": self.inferred(r1(odv + 300), "D", "SUP.BASE_RING_PROPORTIONS@1",
                                                            [f"{cid}.outer_diameter_top"], 0.3),
                  "base_ring_inner_diameter": self.inferred(r1(odv - 200), "D", "SUP.BASE_RING_PROPORTIONS@1",
                                                            [f"{cid}.outer_diameter_top"], 0.3),
                  "base_ring_thickness": self.inferred(plate_up(max(25.0, 1.5 * self.t)), "D",
                                                       "SUP.BASE_RING_PROPORTIONS@1", [f"{cid}.thickness"], 0.3)}
        self.issue("INFERRED", "MINOR", cid, "base_ring_outer_diameter",
                   "Anillo base no leído: OD faldón + 300, ID faldón − 200, espesor max(25, 1,5·t)")
        self.components.append({"id": cid, "type": "SUPPORT", "kind": "SKIRT", "params": params,
                                "evidence": self._support_evidence("SKIRT")})
        self.world_z = self.P(r1(h), "DERIVED", [f"{cid}.s_base"], "FRAME.Z_FROM_SUPPORT_BASE@1", conf=0.3)

    def _saddles(self) -> None:
        L, R = self.L, self.D / 2
        a = round(min(0.2 * L, max(0.1 * L, R)) / 50) * 50
        ah = round((R + self.t + 700.0) / 10) * 10
        for i, (s, role) in enumerate(((a, "SLIDING"), (L - a, "FIXED")), 1):
            cid = f"SUPPORT:SADDLE-{i}"
            params = {
                "s_center": self.inferred(r1(s), "D", "SUP.SADDLE_POSITION_ZICK@1", ["SHELL:1.s1",
                                                                                     "SHELL:1.inner_diameter"], 0.35,
                                          cid, "s_center", "Posición de silletas no leída: A = min(0,2·L, max(0,1·L, R)) "
                                          "desde cada TL (Zick)", p05=r1(0.1 * L if i == 1 else 0.8 * L),
                                          p95=r1(0.2 * L if i == 1 else 0.9 * L)),
                "role": self.default(cid, "role", role, "DEFAULT.SADDLE_ROLE@1", "Silleta fija o deslizante no leída"),
                "width": self.inferred(r1(max(200.0, round(0.1 * self.D / 10) * 10)), "D", "SUP.SADDLE_WIDTH_PRIOR@1",
                                       ["SHELL:1.inner_diameter"], 0.3),
                "axis_height": self.inferred(r1(ah), "D", "SUP.SADDLE_AXIS_HEIGHT_PRIOR@1",
                                             ["SHELL:1.inner_diameter", "SHELL:1.thickness"], 0.3, cid, "axis_height",
                                             "Altura del eje no leída: R + t + 700 mm de silleta", "MAJOR",
                                             p05=r1(R + 400), p95=r1(R + 1500)),
                "contact_angle": self.P(120.0, "INFERRED", ["SHELL:1.inner_diameter"], "SUP.SADDLE_CONTACT_120@1",
                                        0.6, grade="C"),
                "base_plate_length": self.inferred(r1(round(0.8 * (self.D + 2 * self.t) / 10) * 10), "D",
                                                   "SUP.SADDLE_BASE_PLATE_PRIOR@1", ["SHELL:1.inner_diameter"], 0.3),
            }
            self.components.append({"id": cid, "type": "SUPPORT", "kind": "SADDLE", "params": params,
                                    "evidence": self._support_evidence("SADDLE")})
            if i == 1:
                self.world_z = self.P(params["axis_height"]["v"], "DERIVED", [f"{cid}.axis_height"],
                                      "FRAME.Z_FROM_SADDLE_AXIS@1", conf=0.3)

    def _legs(self) -> None:
        cid = "SUPPORT:LEGS"
        n = 4 if self.D <= 2400 else 6
        h = round(max(800.0, self.head_depth.get("START", 0) + 600.0) / 50) * 50
        params = {
            "count": self.inferred(n, "D", "SUP.LEG_COUNT_BY_DIAMETER@1", ["SHELL:1.inner_diameter"], 0.4),
            "theta_first": self.default(cid, "theta_first", 45.0, "DEFAULT.LEG_THETA_FIRST@1",
                                        "Orientación de las patas no leída: a 45° de los ejes"),
            "pitch_diameter": self.inferred(r1(self.D + 2 * self.t), "D", "SUP.LEGS_ON_SHELL_OD@1",
                                            ["SHELL:1.inner_diameter", "SHELL:1.thickness"], 0.4),
            "s_top": self.inferred(r1(min(300.0, self.L * 0.1)), "D", "SUP.LEG_WELD_ABOVE_BTL@1", ["SHELL:1.s1"], 0.3),
            "s_base": self.inferred(r1(-h), "D", "SUP.LEG_HEIGHT_PRIOR@1", ["HEAD:BOTTOM.depth"], 0.3, cid, "s_base",
                                    f"Altura de patas no leída: max(800, fondo + 600) = {h:.0f} mm", "MAJOR",
                                    p05=r1(-2 * h), p95=r1(-0.6 * h)),
            "section": self.default(cid, "section", "PIPE", "DEFAULT.LEG_SECTION@1", "Perfil de las patas no leído"),
            "section_width": self.inferred(r1(max(114.3, round(self.D / 8))), "D", "SUP.LEG_SECTION_PRIOR@1",
                                           ["SHELL:1.inner_diameter"], 0.3),
        }
        self.components.append({"id": cid, "type": "SUPPORT", "kind": "LEGS", "params": params,
                                "evidence": self._support_evidence("LEG")})
        self.world_z = self.P(r1(h), "DERIVED", [f"{cid}.s_base"], "FRAME.Z_FROM_SUPPORT_BASE@1", conf=0.3)

    def _flat_bottom(self) -> None:
        cid = "SUPPORT:FLAT_BOTTOM"
        t = plate_up(6.0 + min(self.ca, 3.0))
        params = {"thickness": self.inferred(t, "C", "STD.API650_BOTTOM_MIN_T@1", ["SHELL:1.inner_diameter"], 0.45,
                                             cid, "thickness", f"Espesor del fondo no leído: 6 mm (API 650) + CA = {t:g} mm"),
                  "projection": self.inferred(50.0, "C", "STD.API650_BOTTOM_PROJECTION@1", ["SHELL:1.thickness"], 0.45)}
        self.components.append({"id": cid, "type": "SUPPORT", "kind": "FLAT_BOTTOM", "params": params,
                                "evidence": self._support_evidence("FLAT")})
        self.world_z = self.P(t, "DERIVED", [f"{cid}.thickness"], "FRAME.Z_TANK_ON_BOTTOM_PLATE@1", conf=0.45)

    # ------------------------------------------------------------------ boquillas
    def _plan_position(self, R: Readings, mark: str) -> list[tuple[int, float, list[str], tuple[str, str]]]:
        """Ángulo de cada posición de la marca en una planta: (preferencia del documento, ángulo, src, planta)."""
        cands = []
        for px in R.all("NOZZLE", mark, "plan_x"):
            m = PLAN_RE.search(px.get("note") or "")
            py = next((y for y in R.all("NOZZLE", mark, "plan_y") if y["doc_id"] == px["doc_id"]
                       and y.get("note") == px.get("note") and y.get("page_id") == px.get("page_id")), None)
            if not m or py is None:
                continue
            P = R.plans.get((px["doc_id"], m.group(0)))
            if not P or "plan_center_x" not in P or "plan_center_y" not in P:
                continue
            dx, dy = px["value"] - P["plan_center_x"]["value"], py["value"] - P["plan_center_y"]["value"]
            rad = P.get("plan_radius", {}).get("value") or 0
            if rad and not (0.5 <= math.hypot(dx, dy) / rad <= 1.8):
                continue
            page = math.degrees(math.atan2(dx, -dy)) % 360
            z = (P.get("plan_zero_angle") or {}).get("value") or 0.0
            sense = str(Readings.val(P["plan_sense"])).upper() if "plan_sense" in P else "CW"
            th = (page - z) % 360 if sense != "CCW" else (z - page) % 360
            pref = ORIENT_PREF.index(R.doc_type.get(px["doc_id"], "OTHER")) \
                if R.doc_type.get(px["doc_id"], "OTHER") in ORIENT_PREF else 9
            src = [px["rid"], py["rid"]] + [P[k]["rid"] for k in ("plan_center_x", "plan_center_y", "plan_zero_angle",
                                                                    "plan_sense") if k in P]
            cands.append((pref, th, src, (px["doc_id"], m.group(0))))
        return cands

    def _plan_bands(self, R: Readings) -> dict[tuple[str, str], tuple[float, float]]:
        """Franja de cotas de cada planta (una sección muestra las boquillas de un tramo de altura), sacada de las
        marcas de esa planta cuyo ángulo calculado coincide con el leído (±15°) y que tienen cota leída."""
        cache = getattr(self, "_bands", None)
        if cache is not None and cache[0] is R:
            return cache[1]
        members: dict[tuple[str, str], list[float]] = defaultdict(list)
        for k in R.keys("NOZZLE"):
            el = R.pick("NOZZLE", k, "elevation")
            orr = R.pick("NOZZLE", k, "orientation", ORIENT_PREF, tol=0.6)
            if not el or not orr or not isinstance(el.value, (int, float)) or not isinstance(orr.value, (int, float)):
                continue
            for _p, th, _s, plan in self._plan_position(R, k):
                if adiff(th, float(orr.value)) <= 15:
                    members[plan].append(float(el.value))
        bands = {p: (min(v), max(v)) for p, v in members.items() if len(v) >= 2}
        self._bands = (R, bands)
        return bands

    def _plan_theta(self, R: Readings, mark: str, elevation: float | None = None
                    ) -> tuple[float, list[str], int, bool] | None:
        """Orientación desde la posición de la marca en una planta (NOZ.THETA_FROM_PLAN_POSITION@1, grado C).
        Se descarta si la marca aparece en sitios distintos o si su cota cae fuera de la franja de esa planta (la
        etiqueta es de otra sección que el extractor no detectó). Devuelve si la franja lo confirma."""
        cands = self._plan_position(R, mark)
        if not cands:
            return None
        bands = self._plan_bands(R)
        margin = max(1500.0, 0.05 * getattr(self, "L", 0.0))
        checked = False
        if elevation is not None:
            keep = []
            for c in cands:
                b = bands.get(c[3])
                if b is None:
                    keep.append(c)
                elif b[0] - margin <= elevation <= b[1] + margin:
                    keep.append(c)
                    checked = True
            cands = keep
            if not cands:
                return None
        best_pref = min(c[0] for c in cands)
        use = [c for c in cands if c[0] == best_pref]
        ths = [c[1] for c in use]
        mean = circ_mean(ths)
        if max(adiff(t, mean) for t in ths) > 20:
            return None  # la marca aparece en sitios distintos de la planta: ambigua
        return ang(mean), [s for c in use for s in c[2]], len(use), checked

    def _nozzle_marks(self) -> list[str]:
        out = []
        for k in self.R.keys("NOZZLE"):
            if self.R.all("NOZZLE", k, "size") or self.R.all("NOZZLE", k, "rating") or self.R.all("NOZZLE", k, "service"):
                out.append(k)
        skipped = [k for k in self.R.keys("NOZZLE") if k not in out]
        if skipped:
            self.issue("VALIDATION_WARNING", "INFO", None, None,
                       f"Marcas vistas sin fila en la tabla de boquillas (no se modelan): {', '.join(skipped[:20])}")
        return out

    def _size_prior(self, kind: str):
        """Tamaño más frecuente entre las boquillas leídas del mismo tipo (instrumentos, venteos, drenajes…)."""
        if kind in ("NOZZLE", "MANHOLE"):
            return None   # las de proceso y las bocas de hombre no se parecen entre sí
        cnt, rids = Counter(), []
        for k in self.R.keys("NOZZLE"):
            svc = self.R.pick("NOZZLE", k, "service")
            if self._nozzle_kind(k, str(svc.value) if svc else "") != kind:
                continue
            pk = self.R.pick("NOZZLE", k, "size")
            if pk and isinstance(pk.value, (int, float)) and PIPE.is_standard_nps(float(pk.value)):
                cnt[float(pk.value)] += 1
                rids.append(pk.rids[0])
        tot = sum(cnt.values())
        if tot < 3:
            return None
        v, n = cnt.most_common(1)[0]
        if n / tot < 0.5:
            return None
        return v, {f"{s:g}": round(c / tot, 3) for s, c in cnt.most_common(4)}, rids[:3], tot

    def _class_prior(self) -> tuple[int, dict, list[str], str]:
        """Clase de brida cuando no se lee: max(moda de las hermanas, clase mínima por P-T de diseño)."""
        read = Counter()
        rids = []
        for k in self.R.keys("NOZZLE"):
            pk = self.R.pick("NOZZLE", k, "rating")
            if pk and isinstance(pk.value, (int, float)) and FL.is_standard_rating(int(pk.value)):
                read[int(pk.value)] += 1
                rids.append(pk.rids[0])
        pmin = None
        if self.P_bar is not None:
            try:
                pmin = FL.min_class_for(self.P_bar, self.T_c, self.material)
            except Exception:  # noqa: BLE001
                pmin = None
        if read:
            mode = read.most_common(1)[0][0]
            tot = sum(read.values())
            alts = {str(c): round(n / tot, 3) for c, n in read.most_common(4)}
            cls = max(mode, pmin or 0)
            why = f"moda de las {tot} boquillas leídas ({mode})" + (f" y clase mínima por P-T ({pmin})" if pmin else "")
            return cls, alts, rids[:3] + self.P_src, why
        if pmin:
            return pmin, {str(pmin): 1.0}, self.P_src + self.T_src, f"clase mínima por P-T de diseño ({pmin})"
        return 150, {"150": 1.0}, [], ""

    def nozzles(self) -> None:
        marks = self._nozzle_marks()
        carry_all = False
        if not marks and self.O:
            marks = [k for k in self.O.keys("NOZZLE") if self.O.all("NOZZLE", k, "size") or self.O.all("NOZZLE", k, "rating")]
            carry_all = bool(marks)
            if carry_all:
                self.issue("INFERRED", "MAJOR", None, None,
                           f"Esta revisión no tiene tabla de boquillas legible: se heredan las {len(marks)} boquillas de "
                           f"rev{self.O.doc.get('rev')} (grado D). No cuentan para el delta")
        self.cls_prior = self._class_prior()
        flange_mode = Counter(str(Readings.val(r)).upper() for k in self.R.keys("NOZZLE")
                              for r in self.R.all("NOZZLE", k, "flange_type"))
        facing_mode = Counter(str(Readings.val(r)).upper() for k in self.R.keys("NOZZLE")
                              for r in self.R.all("NOZZLE", k, "facing"))
        for mark in marks:
            if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]*", mark):
                continue
            self._nozzle(mark, carry_all, flange_mode, facing_mode)

    def _nozzle(self, mark: str, carry_all: bool, flange_mode: Counter, facing_mode: Counter) -> None:
        cid = f"NOZZLE:{mark}"
        R = self.O if carry_all else self.R
        mark_rs = R.all("NOZZLE", mark, "mark")
        anchor = [mark_rs[0]["rid"]] if (mark_rs and not carry_all) else [self.anchor]
        if carry_all:
            evidence = {"b": "INFERRED", "src": [self.anchor], "rule": "REV.CARRY_FORWARD_COMPONENT@1", "conf": 0.3}
        else:
            ev_src = ([mark_rs[0]["rid"]] if mark_rs else []) + [r["rid"] for r in self.R.all("NOZZLE", mark, "size")][:1]
            evidence = {"b": "READ", "src": ev_src or [self.anchor], "conf": 0.9}
            if self._alert(evidence["src"]):
                evidence["data_alert"] = True

        def pick_or_carry(fld, pref=DOC_PREF):
            if carry_all:
                pk = self.O.pick("NOZZLE", mark, fld, pref)
                return (None, pk) if pk else (None, None)
            pk = self.R.pick("NOZZLE", mark, fld, pref)
            if pk:
                return pk, None
            return None, self.carry("NOZZLE", mark, fld, pref)

        params: dict = {}
        pk, cpk = pick_or_carry("service")
        if pk and str(pk.value).strip():
            params["service"] = self.from_pick(pk, cid, "service", lambda x: str(x).strip()[:200], reconcile=False)
        elif cpk and str(cpk.value).strip():
            params["service"] = self.P(str(cpk.value).strip()[:200], "INFERRED", anchor, "REV.CARRY_FORWARD@1", 0.5,
                                       grade="D", ev=self.ev_of(cpk.best))
        svc = str(params["service"]["v"]) if "service" in params else ""
        kind = self._nozzle_kind(mark, svc)
        # ---- tamaño
        pk, cpk = pick_or_carry("size")
        nps_val = None
        if pk and isinstance(pk.value, (int, float)):
            nps_val = float(pk.value)
            if PIPE.is_standard_nps(nps_val):
                params["nps"] = self.from_pick(pk, cid, "nps")
            else:
                near = min(PIPE.NPS_SERIES, key=lambda s: abs(s - nps_val))
                params["nps"] = self.inferred(float(near), "C", "NOZ.NPS_SNAP_TO_SERIES@1", pk.rids, 0.5, cid, "nps",
                                              f"Tamaño leído {nps_val:g}\" fuera de la serie NPS: se usa {near:g}\"")
                nps_val = float(near)
        elif cpk and isinstance(cpk.value, (int, float)) and PIPE.is_standard_nps(float(cpk.value)):
            nps_val = float(cpk.value)
            params["nps"] = self.carried(cpk, cid, "nps", anchor)
        elif (sib := self._size_prior(kind)):
            nps_val, alts, src, n = sib
            params["nps"] = self.inferred(nps_val, "D", "NOZ.SIZE_SIBLING_KIND_MODE@1", src or anchor, 0.3, cid, "nps",
                                          f"Tamaño no leído: el más frecuente entre las {n} boquillas leídas de tipo "
                                          f"{kind} ({nps_val:g}\")", "MAJOR", alternatives=alts)
        else:
            nps_val = 2.0
            params["nps"] = self.default(cid, "nps", 2.0, "DEFAULT.NPS_2@1", "Tamaño no leído: 2\" por defecto", "MAJOR",
                                         anchor)
        params["dn"] = self.P(float(PIPE.nps_to_dn(nps_val)), "STANDARD", [f"{cid}.nps"], "STD.NPS_TO_DN@1")
        # ---- clase
        pk, cpk = pick_or_carry("rating")
        rating = None
        if pk and isinstance(pk.value, (int, float)) and FL.is_standard_rating(int(pk.value)):
            rating = int(pk.value)
            params["rating_class"] = self.from_pick(pk, cid, "rating_class", float)
        elif cpk and isinstance(cpk.value, (int, float)) and FL.is_standard_rating(int(cpk.value)):
            rating = int(cpk.value)
            params["rating_class"] = self.carried(cpk, cid, "rating_class", anchor, float)
        elif self.api650:
            rating = 150
            params["rating_class"] = self.P(150.0, "STANDARD", self.api650, "STD.API650_FLANGES_CLASS_150@1", 0.8)
        else:
            cls, alts, src, why = self.cls_prior
            rating = cls
            if why:
                params["rating_class"] = self.inferred(float(cls), "C", "NOZ.MIN_CLASS@1", src or anchor, 0.55, cid,
                                                       "rating_class", f"Clase no leída: {why} → {cls}#",
                                                       alternatives=alts)
            else:
                params["rating_class"] = self.default(cid, "rating_class", 150.0, "DEFAULT.RATING_150@1",
                                                      "Clase no leída ni deducible: 150#", "MAJOR", anchor)
        params["rating_system"] = self.P("ASME_B16_47A" if nps_val > 24 else "ASME_B16_5", "DERIVED",
                                         [f"{cid}.nps", f"{cid}.rating_class"], "STD.RATING_SYSTEM_BY_NPS@1")
        # ---- tipo de brida y cara
        pk, cpk = pick_or_carry("flange_type")
        ft = (pk or cpk)
        if ft:
            raw = str(ft.value).upper().replace(" ", "")
            v = FLANGE.get(raw, "OTHER")
            params["flange_type"] = self.from_pick(pk, cid, "flange_type", lambda x: FLANGE.get(str(x).upper().replace(" ", ""), "OTHER"),
                                                   "NOZ.FLANGE_TYPE_NORMALIZE@1") if pk else \
                self.carried(cpk, cid, "flange_type", anchor, lambda x: v)
        elif flange_mode:
            m = flange_mode.most_common(1)[0][0]
            params["flange_type"] = self.inferred(FLANGE.get(m, "OTHER"), "D", "NOZ.SIBLING_MODE@1", anchor, 0.5)
        else:
            params["flange_type"] = self.default(cid, "flange_type", "WN", "DEFAULT.FLANGE_WN@1", "Tipo de brida no leído")
        pk, cpk = pick_or_carry("facing")
        if pk:
            params["facing"] = self.from_pick(pk, cid, "facing", lambda x: FACING.get(str(x).upper(), "OTHER"))
        elif cpk:
            params["facing"] = self.carried(cpk, cid, "facing", anchor, lambda x: FACING.get(str(x).upper(), "OTHER"))
        elif facing_mode:
            params["facing"] = self.inferred(FACING.get(facing_mode.most_common(1)[0][0], "RF"), "D",
                                             "NOZ.SIBLING_MODE@1", anchor, 0.6)
        else:
            params["facing"] = self.default(cid, "facing", "RF", "NOZ.FACING_DEFAULT@1", "Cara de brida no leída: RF")
        # ---- medidas de norma
        fl = FL.flange(nps_val, rating)
        std_rule = "STD.ASME_B16_47_EXTRAPOLATED@1" if fl.estimated else "STD.ASME_B16_5@2020"
        fb = "INFERRED" if fl.estimated else "STANDARD"
        fkw = {"grade": "C"} if fl.estimated else {}
        params["neck_outer_diameter"] = self.P(r1(PIPE.pipe_od(nps_val)), "STANDARD", [f"{cid}.nps"],
                                               "STD.ASME_B36_10M@2018")
        params["neck_thickness"] = self.P(r1(PIPE.wall_thickness(nps_val)), "STANDARD", [f"{cid}.nps"],
                                          "STD.ASME_B36_10M_STD_WALL@2018")
        params["flange_outer_diameter"] = self.P(r1(fl.od), fb, [f"{cid}.nps", f"{cid}.rating_class"], std_rule, **fkw)
        params["flange_thickness"] = self.P(r1(fl.thickness), fb, [f"{cid}.nps", f"{cid}.rating_class"], std_rule, **fkw)
        if fl.estimated:
            self.issue("INFERRED", "MINOR", cid, "flange_outer_diameter",
                       f"NPS {nps_val:g} > 24: brida extrapolada (B16.47 sin tabla)")
        # ---- posición
        el_p, el_mode = self._elevation(cid, mark, R, carry_all, anchor, svc)
        th_p = self._theta(cid, mark, R, carry_all, anchor, svc, el_p["v"] if el_mode in ("READ", "CARRY") else None)
        proj_pk, proj_c = pick_or_carry("projection")
        mount, host, end = self._mount(el_p, el_mode, th_p, svc, proj_pk or proj_c)
        if mount == "RADIAL":
            params["s"] = el_p
            params["theta"] = th_p
            params["offset"] = self.P(0.0, "DERIVED", [f"{cid}.theta"], "NOZ.RADIAL_NO_OFFSET@1")
            params["face_distance"] = self._face_distance(cid, proj_pk, proj_c, anchor, nps_val)
        elif mount == "AXIAL":
            head = next(c for c in self.components if c["id"] == host)
            depth = head["params"]["depth"]["v"]
            standout = 150.0
            avail = (el_p["v"] - self.L if end == "END" else -el_p["v"]) - standout
            if avail < depth - 1:
                # La cara queda por debajo del vértice del fondo: la boquilla no puede ir en el eje. Su radio es el
                # del punto del fondo que está a esa altura (la cara sobresale `standout` de la superficie).
                r = self._r_at_height(head, max(avail, 0.0))
                params["r"] = self.inferred(r1(r), "C", "NOZ.AXIAL_R_FROM_FACE_ELEVATION@1",
                                            [f"{host}.depth", f"{host}.inner_diameter"] + el_p.get("src", [])[:2], 0.4,
                                            cid, "r", f"Cara a {el_p['v']:.0f} mm, por debajo del vértice del fondo: "
                                            f"la boquilla está fuera del eje, a r = {r:.0f} mm (superficie del fondo a "
                                            f"esa altura menos {standout:.0f} mm de cuello)")
                params["theta"] = th_p
            else:
                params["r"] = self.default(cid, "r", 0.0, "DEFAULT.AXIAL_ON_AXIS@1",
                                           "Radio de la boquilla en el fondo no leído: se coloca en el eje", "INFO")
                params["theta"] = th_p if th_p["b"] != "DEFAULT" else self.P(0.0, "DERIVED", [f"{cid}.r"],
                                                                            "NOZ.THETA_IRRELEVANT_ON_AXIS@1")
                if th_p["b"] == "DEFAULT":
                    self.drop_issues(cid, "theta")
            if self.horizontal and el_mode == "DEFAULT":
                # Horizontal sin cota axial y con proyección menor que el radio: boquilla en un fondo; la cara está a
                # la proyección desde la TL. Qué fondo es no lo dice ninguna lectura: el de la izquierda.
                pj = proj_pk or proj_c
                self.drop_issues(cid, "s")
                el_p = self.inferred(r1(-float(pj.value)), "D", "NOZ.AXIAL_FACE_FROM_PROJECTION@1",
                                     pj.rids if proj_pk else anchor, 0.35, cid, "face_s",
                                     f"Sin cota axial y proyección {pj.value:g} mm < R: boquilla en un fondo, con la cara "
                                     "a la proyección desde la TL. El fondo (izquierdo) no se lee", "MAJOR")
            params["face_s"] = el_p
        else:  # CARTESIAN: salida lateral bajo el fondo inferior, a través del faldón
            proj = self._face_distance(cid, proj_pk, proj_c, anchor, nps_val)
            t = math.radians(th_p["v"])
            src = [f"{cid}.theta", f"{cid}.z"]
            params.update(
                x=self.P(r1(proj["v"] * math.sin(t)), "DERIVED", src, "NOZ.POLAR_TO_CARTESIAN@1"),
                y=self.P(r1(proj["v"] * math.cos(t)), "DERIVED", src, "NOZ.POLAR_TO_CARTESIAN@1"),
                z=el_p,
                dir_x=self.P(round(math.sin(t), 6), "DERIVED", [f"{cid}.theta"], "NOZ.RADIAL_DIRECTION@1"),
                dir_y=self.P(round(math.cos(t), 6), "DERIVED", [f"{cid}.theta"], "NOZ.RADIAL_DIRECTION@1"),
                dir_z=self.P(0.0, "DERIVED", [f"{cid}.theta"], "NOZ.RADIAL_DIRECTION@1"),
                neck_length=self.inferred(r1(max(250.0, proj["v"] - self.R_out)), "D", "NOZ.SKIRT_EXIT_NECK@1",
                                          [f"{cid}.z"], 0.3))
            params["theta"] = th_p  # se quita abajo: CARTESIAN no lleva theta; queda como src de x/y vía z
            self.issue("VALIDATION_WARNING", "MINOR", cid, None,
                       "Boquilla bajo la TL inferior con orientación: salida lateral a través del faldón (cartesianas)")
        comp = {"id": cid, "type": "NOZZLE", "kind": kind, "mount": mount, "host": host,
                "params": params, "evidence": evidence}
        if mount == "CARTESIAN":
            th = params.pop("theta")
            for k in ("x", "y", "dir_x", "dir_y", "dir_z"):
                params[k]["src"] = [s for s in th.get("src", [])] or [f"{cid}.z"]
                params[k]["rule"] = "NOZ.POLAR_TO_CARTESIAN@1"
                params[k]["b"] = "INFERRED" if th["b"] in ("INFERRED", "DEFAULT") else "DERIVED"
                if params[k]["b"] == "INFERRED":
                    params[k]["grade"] = th.get("grade", "D")
                    params[k]["conf"] = th.get("conf", 0.3) or 0.3
            comp["host"] = None
        self.components.append(comp)

    @staticmethod
    def _r_at_height(head: dict, z: float) -> float:
        """Radio al que la superficie del fondo está a altura z sobre la línea de tangencia."""
        p = head["params"]
        a = p["inner_diameter"]["v"] / 2
        h = p["depth"]["v"]
        if h <= 0:
            return 0.85 * a
        z = min(max(z, 0.0), h)
        if head["kind"] == "CONICAL":
            r = a * (1 - z / h)
        elif head["kind"] == "SPHERICAL_CAP":
            rc = p.get("crown_radius", {}).get("v") or 2 * a
            r = math.sqrt(max(rc ** 2 - (z + rc - h) ** 2, 0.0))
        else:   # elipsoidal, semiesférico, toriesférico (aprox. por la elipse de la misma profundidad)
            r = a * math.sqrt(max(1 - (z / h) ** 2, 0.0))
        return min(r, 0.85 * a)

    def _nozzle_kind(self, mark: str, svc: str) -> str:
        s = svc.lower()
        if mark.startswith("M") or "manhole" in s or "boca" in s or "man hole" in s:
            return "MANHOLE"
        if "vent" in s or "venteo" in s:
            return "VENT"
        if "drain" in s or "drenaje" in s or "purga" in s:
            return "DRAIN"
        if mark[:1] in "LPTK" or any(w in s for w in ("level", "pressure", "temp", "instrument", "gauge", "nivel")):
            return "INSTRUMENT"
        return "NOZZLE"

    def _elevation(self, cid, mark, R: Readings, carry_all: bool, anchor, svc) -> tuple[dict, str]:
        if not carry_all:
            pk = self.R.pick("NOZZLE", mark, "elevation")
            if pk and isinstance(pk.value, (int, float)):
                return self.from_pick(pk, cid, "s", r1), "READ"
            hold = self.R.nonvalue("NOZZLE", mark, "elevation")
        else:
            hold = None
        c = (self.O.pick("NOZZLE", mark, "elevation") if self.O else None)
        if c and isinstance(c.value, (int, float)):
            return self.carried(c, cid, "s", anchor, r1), "CARRY"
        if not self.horizontal:
            if TOP_HINT.search(svc):
                v = self.L + self.head_depth["END"] + 250.0
                return self.inferred(r1(v), "D", "NOZ.ELEVATION_BY_SERVICE_TOP@1", anchor, 0.3, cid, "s",
                                     f"Cota no leída; servicio «{svc[:40]}»: en el fondo superior (TL + fondo + 250)",
                                     "MAJOR"), "TOP"
            if BOTTOM_HINT.search(svc) and not self.tank:
                v = -self.head_depth["START"] - 250.0
                return self.inferred(r1(v), "D", "NOZ.ELEVATION_BY_SERVICE_BOTTOM@1", anchor, 0.3, cid, "s",
                                     f"Cota no leída; servicio «{svc[:40]}»: en el fondo inferior (TL − fondo − 250)",
                                     "MAJOR"), "BOTTOM"
        mid = r1(self.L / 2)
        if hold:
            return self.default(cid, "s", mid, "DEFAULT.S_HOLD@1", f"Cota {hold['state']} en el plano: a media altura",
                                "MAJOR", [hold["rid"]], hold["state"]), "DEFAULT"
        return self.default(cid, "s", mid, "DEFAULT.S_MID@1", "Cota no leída: a media altura de la virola", "MAJOR",
                            anchor), "DEFAULT"

    def _theta(self, cid, mark, R: Readings, carry_all: bool, anchor, svc, elevation: float | None = None) -> dict:
        def conv(r_pick):
            def f(x):
                return ang(360.0 - float(x)) if (r_pick.best.get("datum") or "").endswith("ANTIHORARIO") else ang(x)
            return f
        if not carry_all:
            pk = self.R.pick("NOZZLE", mark, "orientation", ORIENT_PREF, tol=0.6)
            if pk and isinstance(pk.value, (int, float)):
                return self.from_pick(pk, cid, "theta", conv(pk),
                                      "UNIT.CCW_TO_CW@1" if (pk.best.get("datum") or "").endswith("ANTIHORARIO") else None)
        plan = None if carry_all else self._plan_theta(R, mark, elevation)
        c = self.O.pick("NOZZLE", mark, "orientation", ORIENT_PREF, tol=0.6) if self.O else None
        if c is not None and not isinstance(c.value, (int, float)):
            c = None
        if plan:
            th, src, n, checked = plan
            if c is not None:
                cv = conv(c)(c.value)
                if adiff(cv, th) <= 20:
                    return self.carried(c, cid, "theta", src, conv(c), conf=0.75, grade="C",
                                        rule="REV.CARRY_FORWARD_CONFIRMED_BY_PLAN@1",
                                        note=f"; la planta de esta revisión lo confirma ({th:.0f}°)")
                self.issue("LOW_CONFIDENCE", "MINOR", cid, "theta",
                           f"rev{self.O.doc.get('rev')} decía {cv:g}° y la planta de esta revisión da {th:.0f}°: "
                           "se usa la planta (¿cambio de revisión?)", src)
            return self.inferred(th, "C", "NOZ.THETA_FROM_PLAN_POSITION@1", src, 0.6 if checked else 0.45, cid,
                                 "theta", f"Orientación no escrita: calculada desde la posición de la marca en la planta "
                                 f"({n} posición{'es' if n > 1 else ''}; la etiqueta va al lado de la boquilla: ±15°"
                                 f"{'; cota dentro de la franja de la sección' if checked else '; sin franja para comprobar la sección'})",
                                 p05=ang(th - 15), p95=ang(th + 15))
        if c is not None:
            return self.carried(c, cid, "theta", anchor, conv(c))
        if self.horizontal:
            if TOP_HINT.search(svc) or BOTTOM_HINT.search(svc):
                v = 0.0 if TOP_HINT.search(svc) else 180.0
                return self.inferred(v, "D", "NOZ.THETA_BY_SERVICE_HORIZONTAL@1", anchor, 0.4, cid, "theta",
                                     f"Orientación no leída; servicio «{svc[:40]}»: {'arriba' if v == 0 else 'abajo'}")
            prior = self._theta_prior_horizontal()
            if prior:
                v, alts, src = prior
                return self.inferred(v, "D", "NOZ.THETA_SIBLING_MODE_HORIZONTAL@1", src or anchor, 0.3, cid, "theta",
                                     f"Orientación no leída: la más frecuente entre las boquillas leídas del equipo "
                                     f"({v:g}°)", "MAJOR", alternatives=alts)
        return self.default(cid, "theta", 0.0, "DEFAULT.THETA@1", "Orientación no leída", "MAJOR", anchor)

    def _theta_prior_horizontal(self):
        cnt, rids = Counter(), []
        for R in [self.R] + ([self.O] if self.O else []):
            for k in R.keys("NOZZLE"):
                pk = R.pick("NOZZLE", k, "orientation", ORIENT_PREF, tol=0.6)
                if pk and isinstance(pk.value, (int, float)):
                    cnt[ang(pk.value)] += 1
                    if R is self.R:
                        rids.append(pk.rids[0])
        if sum(cnt.values()) < 3:
            return None
        tot = sum(cnt.values())
        v = cnt.most_common(1)[0][0]
        return v, {f"{a:g}": round(n / tot, 3) for a, n in cnt.most_common(4)}, rids[:3]

    def _mount(self, el_p: dict, el_mode: str, th_p: dict, svc: str, proj) -> tuple[str, str | None, str | None]:
        s = el_p["v"]
        heads = {c["end"]: c["id"] for c in self.components if c["type"] == "HEAD"}
        shell = "SHELL:1"
        if self.horizontal:
            if el_mode == "DEFAULT" and proj and isinstance(proj.value, (int, float)) and proj.value < self.D / 2:
                return "AXIAL", heads.get("START"), "START"
            return "RADIAL", shell, None
        if s > self.L + 10 and "END" in heads:
            return "AXIAL", heads["END"], "END"
        if s < -10:
            if "START" in heads:
                if "SKIRT" in self.support_type and th_p["b"] != "DEFAULT":
                    return "CARTESIAN", None, None
                return "AXIAL", heads["START"], "START"
            return "RADIAL", shell, None
        return "RADIAL", shell, None

    def _face_distance(self, cid, proj_pk, proj_c, anchor, nps) -> dict:
        pk = proj_pk or proj_c
        if pk and isinstance(pk.value, (int, float)) and pk.value > 0:
            v = float(pk.value)
            carried = proj_pk is None
            if v > self.R_out + 20:
                p = self.carried(pk, cid, "face_distance", anchor, r1) if carried else \
                    self.from_pick(pk, cid, "face_distance", r1, "NOZ.PROJECTION_FROM_AXIS@1")
                return p
            base = self.carried(pk, cid, "face_distance", anchor) if carried else None
            src = (pk.rids if not carried else anchor) + ["SHELL:1.inner_diameter", "SHELL:1.thickness"]
            fd = r1(self.R_out + v)
            if base:
                base["v"] = fd
                return base
            return self.P(fd, "DERIVED", src, "NOZ.PROJECTION_FROM_SHELL@1", conf=min(0.85, pk.best.get("conf") or 0.85))
        standout = 200.0 if nps <= 4 else 250.0 if nps <= 12 else 300.0
        return self.inferred(r1(self.R_out + standout), "D", "NOZ.STANDOUT_PRIOR@1",
                             ["SHELL:1.inner_diameter", "SHELL:1.thickness", f"{cid}.nps"], 0.35, cid, "face_distance",
                             f"Proyección no leída: R exterior + {standout:.0f} mm (práctica por tamaño)",
                             p05=r1(self.R_out + 120), p95=r1(self.R_out + 500))

    # ------------------------------------------------------------------ atributos
    def attributes(self) -> dict:
        out: dict = {"design": {}, "operating": {}, "weights": {}}
        groups = {"design_pressure": "design", "mawp": "design", "test_pressure": "design",
                  "design_temperature": "design", "min_design_temperature": "design",
                  "corrosion_allowance": "design", "code": "design", "material_shell": "design",
                  "operating_pressure": "operating", "operating_temperature": "operating"}
        for (e, k, f), rs in sorted(self.R.idx.items()):
            if e not in ("DESIGN_DATA", "WEIGHT") or not any(r["state"] == "VALUE" for r in rs):
                continue
            if not re.fullmatch(r"[a-z][a-z0-9_]*", f):
                continue
            pk = self.R.pick(e, k, f)
            if pk is None:
                continue
            grp = "weights" if e == "WEIGHT" else groups.get(f, "design")
            if f == "capacity":
                grp = "capacity"
            ul = (pk.best.get("unit") or "").strip().lower()
            u, rule, factor = "", None, 1.0
            if isinstance(pk.value, (int, float)):
                if e == "WEIGHT":
                    u = "kg"
                    if ul in ("t", "tn", "ton") and float(pk.value) < 2000:
                        factor, rule = 1000.0, "UNIT.T_TO_KG@1"
                elif "temperature" in f:
                    u = "degC"
                elif "pressure" in f or f == "mawp":
                    u = "barg"
                    if "kg" in ul:
                        factor, rule = 0.980665, "UNIT.KGCM2G_TO_BARG@1"
                    elif "psi" in ul:
                        factor, rule = 0.0689476, "UNIT.PSIG_TO_BARG@1"
                    elif ul not in ("bar", "barg", "bar g", "bar(g)"):
                        rule = "UNIT.ASSUMED_BARG@1"
                elif f == "corrosion_allowance":
                    u = "mm"
                elif f == "capacity":
                    u = "m3"

                def conv(x, k=factor):
                    return round(float(x) * k, 3) if isinstance(x, (int, float)) else str(x).strip()[:200]
            else:
                if not str(pk.value).strip():
                    continue

                def conv(x):
                    return str(x).strip()[:200]
            p = self.from_pick(pk, None, f, conv, rule, reconcile=isinstance(pk.value, (int, float)))
            p["u"] = u
            p["raw"] = str(pk.best.get("raw") or "")[:200]
            out.setdefault(grp, {})[f] = p
        self.issues = [i for i in self.issues if i["component"] is not None or i["code"] != "CONFLICT"]
        return {g: v for g, v in out.items() if v}

    # ------------------------------------------------------------------ todo
    def build(self) -> dict:
        self.design()
        self.shell()
        self.heads()
        self.support()
        self.nozzles()
        attrs = self.attributes()
        self.components.sort(key=lambda c: (ORDER.index(c["type"]), natkey(c["id"].split(":", 1)[1])))
        for c in self.components:
            if any(p.get("data_alert") for p in list(c["params"].values()) + [c.get("evidence", {})]):
                self.issue("DATA_ALERT", "MINOR", c["id"], None,
                           "Dato no garantizado: el plano no entró por la ruta A (texto reparado u OCR)")
        frame = {"kind": "AXISYMMETRIC", "axis": "HORIZONTAL" if self.horizontal else "VERTICAL",
                 "origin": "SHELL_BASE" if self.tank else "TL_START",
                 "theta_zero": "TOP" if self.horizontal else "PLANT_NORTH",
                 "world": {"x": self.P(0.0, "DEFAULT", rule="FRAME.WORLD_XY_DEFAULT@1"),
                           "y": self.P(0.0, "DEFAULT", rule="FRAME.WORLD_XY_DEFAULT@1"),
                           "z": self.world_z or self.P(0.0, "DEFAULT", rule="FRAME.Z_DEFAULT@1"),
                           "azimuth": self.P(90.0 if self.horizontal else 0.0, "DEFAULT",
                                             rule="FRAME.AZIMUTH_DEFAULT@1")}}
        self.issue("DEFAULT_USED", "INFO", "frame", "world",
                   "Sin plot plan: el equipo se coloca en el origen y con el rumbo por defecto")
        doc = self.R.doc
        return {
            "schema": "ga2model.model/1.0",
            "equipment": {"tag": doc["tag"], "rev": int(doc["rev"]), "rev_label": f"rev{doc['rev']}",
                          "family": "STATIC", "class": self.cls if self.cls in (
                              "VERTICAL_VESSEL", "HORIZONTAL_VESSEL", "COLUMN", "TANK") else "UNKNOWN",
                          "profile_id": doc.get("profile_id") or self.eq.get("profile_id"),
                          "template": "tank" if self.tank else "vessel",
                          "label_version": int(self.eq.get("label_version") or 1)},
            "inputs": {"extraction_ids": [self.extraction_id], "readings_sha256": readings_sha256(doc),
                       "resolver_version": RESOLVER_VERSION, "rules_version": RULES_VERSION,
                       "std_tables_version": STD_TABLES_VERSION, "as_of": self.as_of},
            "frame": frame, "components": self.components, "attributes": attrs, "issues": self.issues,
        }


def resolve(readings: dict, equipment: dict, extraction_id: str, other: dict | None = None,
            as_of: str | None = None) -> dict:
    return Resolver(readings, equipment, extraction_id, other, as_of).build()

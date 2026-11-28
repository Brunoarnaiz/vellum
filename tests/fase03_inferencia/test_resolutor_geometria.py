"""Posición de las boquillas sin cota u orientación leída (fase 03): lo que mueve la geometría del IFC.

Sobre los JSON crudos reales del contrato (VELLUM_DATOS/contratos/reales) con filas silver sintéticas:

* cota desde la posición de la marca en un alzado (recta con las boquillas de cota leída);
* orientación desde la posición de la marca en una planta (centro, sentido y cero ajustados con anclas);
* altura del faldón desde la nota «bottom TL is … mm from grade»;
* las que siguen sin posición no se dibujan unas encima de otras (y las de fondo con orientación salen del eje);
* un campo en HOLD en el plano sí se predice (antes la predicción se perdía en silencio).
"""
from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path

import pytest

from vellum.core.contrato import esquema as S
from vellum.fase03_inferencia.reglas import motor as ENG
from vellum.fase03_inferencia.reglas.base import Grade, Proposal, Scope
from vellum.fase03_inferencia.resolutor.a_to_em import readings_to_em
from vellum.fase03_inferencia.resolutor.em_to_b import _declash
from vellum.fase03_inferencia.resolutor.proceso import resolve
from vellum.fase03_inferencia.resolutor.contexto_silver import SilverContext

ROOT = Path(__file__).resolve().parents[2]
# JSON crudos reales del contrato: fuera de git (VELLUM_DATOS/contratos/reales); sin ellos estos tests se omiten
REALES = Path(os.environ.get("VELLUM_DATOS") or ROOT / "data") / "contratos" / "reales"


def _real_lecturas(name: str) -> dict:
    f = REALES / f"{name}.lecturas.json"
    if not f.exists():
        pytest.skip(f"sin ejemplos reales en {REALES} (VELLUM_DATOS)")
    return json.loads(f.read_text(encoding="utf-8"))
AS_OF = "2026-11-27T03:00:00Z"
EQ = {"equipment_id": "eq-bf", "tag": "KX-C-0001", "equipment_class": "COLUMN", "support_type": "SKIRT"}


def _rd() -> dict:
    return _real_lecturas("KX-C-0001_rev2")


def _doc(d: dict) -> tuple[str, str]:
    doc_id = d["documents"][0]["doc_id"]
    return doc_id, f"{doc_id}_p001_v1"


def _span(doc_id: str, page_id: str, sid: str, kind: str, text: str, x: float, y: float, rid: str = "g1",
          value: float | None = None) -> dict:
    return {"span_id": sid, "doc_id": doc_id, "page_id": page_id, "region_id": rid, "token_kind": kind, "text": text,
            "numeric_value": value, "is_visible": True, "font_size": 2.5,
            "bbox_pt": {"x0": x - 3, "y0": y - 1.5, "x1": x + 3, "y1": y + 1.5}}


def _region(doc_id: str, page_id: str, kind: str, rid: str = "g1") -> dict:
    return {"region_id": rid, "doc_id": doc_id, "page_id": page_id, "region_type": kind,
            "bbox_pt": {"x0": 0, "y0": 0, "x1": 800, "y1": 800}}


def _read_elev(em: S.EquipmentModel) -> dict[str, float]:
    return {n.key: S.mm(n.elevation) for n in em.nozzles
            if n.elevation is not None and n.elevation.value is not None and n.elevation.method != S.Method.INFERRED}


# ------------------------------------------------------------------ cota desde el alzado
def test_cota_por_la_posicion_de_la_marca_en_el_alzado():
    d = _rd()
    em0 = readings_to_em(copy.deepcopy(d), EQ).model
    known = _read_elev(em0)
    anchors = sorted(known)[:6]
    target = sorted(known)[6]
    d["readings"] = [r for r in d["readings"] if not (r["entity"] == "NOZZLE" and r["key"] == target
                                                      and r["field"] == "elevation")]
    em = readings_to_em(d, EQ).model
    assert next(n for n in em.nozzles if n.key == target).elevation.value is None
    doc_id, page_id = _doc(d)
    y = lambda e: 700.0 - e / 50.0  # escala 1:~140, y de página hacia abajo  # noqa: E731
    want = 12345.0
    spans = [_span(doc_id, page_id, f"s{i}", "NOZZLE_MARK", mk, 300.0, y(known[mk])) for i, mk in enumerate(anchors)]
    spans.append(_span(doc_id, page_id, "st", "NOZZLE_MARK", target, 300.0, y(want)))
    ctx = SilverContext(regions=[_region(doc_id, page_id, "VIEW_ELEVATION")], spans=spans)
    props = ctx._view_marks(em, {n.key: ["r:x"] for n in em.nozzles})
    p = next(p for p in props if p.path == f"nozzles[{target}].elevation")
    assert abs(p.value - want) <= 1.0 and p.rule_id == "SILVER.VIEW_MARK_POSITION@1" and p.grade == Grade.C
    assert ctx.evidence[p.path]["ref"] == "st"


def test_cota_no_se_propone_con_anclas_degeneradas():
    d = _rd()
    em = readings_to_em(d, EQ).model
    known = _read_elev(em)
    doc_id, page_id = _doc(d)
    todo = next(n.key for n in em.nozzles if n.elevation is not None and n.elevation.value is None) \
        if any(n.elevation is not None and n.elevation.value is None for n in em.nozzles) else None
    if todo is None:
        return
    # todas las anclas en la misma coordenada: no hay recta
    spans = [_span(doc_id, page_id, f"s{i}", "NOZZLE_MARK", mk, 300.0, 400.0) for i, mk in enumerate(sorted(known)[:6])]
    spans.append(_span(doc_id, page_id, "st", "NOZZLE_MARK", todo, 300.0, 380.0))
    ctx = SilverContext(regions=[_region(doc_id, page_id, "VIEW_ELEVATION")], spans=spans)
    assert ctx._view_marks(em, {n.key: ["r:x"] for n in em.nozzles}) == []


# ------------------------------------------------------------------ orientación desde la planta
def _plan_case(sense: float):
    d = _rd()
    em0 = readings_to_em(copy.deepcopy(d), EQ).model
    known = {n.key: float(n.orientation.value) for n in em0.nozzles if n.orientation is not None
             and n.orientation.value is not None and n.orientation.method != S.Method.INFERRED}
    picks, seen = [], set()
    for mk, th in sorted(known.items(), key=lambda kv: kv[1]):
        if round(th / 30) not in seen:
            picks.append(mk)
            seen.add(round(th / 30))
    target = next(mk for mk in sorted(known) if mk not in picks)
    d["readings"] = [r for r in d["readings"] if not (r["entity"] == "NOZZLE" and r["key"] == target
                                                      and r["field"] in ("orientation", "plan_x", "plan_y"))]
    em = readings_to_em(d, EQ).model
    doc_id, page_id = _doc(d)
    cx, cy, rr = 400.0, 400.0, 150.0

    def pos(th):
        t = math.radians(th)
        return cx + sense * rr * math.sin(t), cy - rr * math.cos(t)
    spans = [_span(doc_id, page_id, f"s{i}", "NOZZLE_MARK", mk, *pos(known[mk])) for i, mk in enumerate(picks)]
    spans.append(_span(doc_id, page_id, "st", "NOZZLE_MARK", target, *pos(140.0)))
    ctx = SilverContext(regions=[_region(doc_id, page_id, "VIEW_SECTION")], spans=spans)
    return ctx._plan_fit(em, {n.key: ["r:x"] for n in em.nozzles}), target


def test_orientacion_por_la_posicion_de_la_marca_en_la_planta_horaria_y_antihoraria():
    for sense in (1.0, -1.0):
        props, target = _plan_case(sense)
        p = next(p for p in props if p.path == f"nozzles[{target}].orientation")
        assert abs(p.value - 140.0) <= 0.5 and p.rule_id == "SILVER.PLAN_MARK_FIT@1", (sense, p.value)


# ------------------------------------------------------------------ faldón desde la nota
def test_altura_del_faldon_desde_la_nota_bottom_tl_from_grade():
    d = _rd()
    d["readings"] = [r for r in d["readings"] if not (r["entity"] == "SUPPORT" and r["key"] == "SKIRT"
                                                      and r["field"] in ("height", "elevation_top", "elevation_base"))]
    doc_id, page_id = _doc(d)
    ctx = SilverContext(spans=[_span(doc_id, page_id, "sn", "TEXT",
                                     "Vessel bottom TL is 4900mm from grade to be confirmed during detail", 100, 100,
                                     rid="n1")])
    res = resolve(d, as_of=AS_OF, equipment=EQ, silver=ctx, gaps=True)
    assert res.errors == [], res.errors[:3]
    sk = next(c for c in res.model["components"] if c["id"] == "SUPPORT:SKIRT")["params"]["s_base"]
    assert sk["v"] == -4900.0 and sk["rule"] == "SILVER.NOTE_BTL_ABOVE_GRADE@1"


# ------------------------------------------------------------------ sin posición: no se apilan
class _Stub:
    def __init__(self):
        self.issues = []

    def _issue(self, code, sev, cid, param, msg, src=None):
        self.issues.append((code, cid, msg))


def _p(v, b="DEFAULT", **kw):
    return {"v": v, "b": b, "conf": 0, **kw}


def _faces(comps):
    out = {}
    for c in comps:
        if c["type"] != "NOZZLE":
            continue
        p = {k: (v["v"] if isinstance(v, dict) else None) for k, v in c["params"].items()}
        rf = p["flange_outer_diameter"] / 2
        if c["mount"] == "RADIAL":
            t = math.radians(p["theta"])
            out[c["id"]] = ((p["face_distance"] * math.sin(t), p["face_distance"] * math.cos(t), p["s"]), rf)
        else:
            t = math.radians(p.get("theta") or 0)
            r = p.get("r") or 0
            out[c["id"]] = ((r * math.sin(t), r * math.cos(t), p["face_s"]), rf)
    return out


def _clashes(comps):
    f = _faces(comps)
    ks = sorted(f)
    return [(a, b) for i, a in enumerate(ks) for b in ks[i + 1:]
            if math.dist(f[a][0], f[b][0]) < f[a][1] + f[b][1]]


def test_boquillas_sin_posicion_no_se_dibujan_una_encima_de_otra():
    shell = {"id": "SHELL:1", "type": "SHELL", "params": {"s0": _p(0.0, "READ"), "s1": _p(10000.0, "READ"),
                                                          "inner_diameter": _p(2000.0, "READ")}}
    def noz(mk, s, th, sb="DEFAULT", tb="DEFAULT"):
        return {"id": f"NOZZLE:{mk}", "type": "NOZZLE", "mount": "RADIAL", "host": "SHELL:1",
                "params": {"s": _p(s, sb), "theta": _p(th, tb), "face_distance": _p(1300.0, "DERIVED"),
                           "flange_outer_diameter": _p(300.0, "STANDARD")}}
    comps = [shell, noz("N1", 5000.0, 0.0), noz("N2", 5000.0, 0.0), noz("N3", 5000.0, 0.0),
             noz("K1", 5000.0, 0.0, "READ", "READ")]
    st = _Stub()
    _declash(comps, st)
    assert _clashes(comps) == []
    k1 = next(c for c in comps if c["id"] == "NOZZLE:K1")["params"]
    assert (k1["s"]["v"], k1["theta"]["v"]) == (5000.0, 0.0)  # lo leído no se mueve
    moved = [c for c in comps if c["id"] != "NOZZLE:K1" and c["type"] == "NOZZLE"]
    assert all(c["params"]["s"]["b"] == "DEFAULT" and c["params"]["theta"]["b"] == "DEFAULT" for c in moved)
    assert any(code == "DEFAULT_USED" for code, _c, _m in st.issues)


def test_boquilla_de_fondo_con_orientacion_sale_del_eje():
    head = {"id": "HEAD:BOTTOM", "type": "HEAD", "params": {"inner_diameter": _p(2500.0, "READ"),
                                                            "s_tangent": _p(0.0, "READ"), "depth": _p(625.0, "DERIVED")}}
    def ax(mk, th):
        return {"id": f"NOZZLE:{mk}", "type": "NOZZLE", "mount": "AXIAL", "host": "HEAD:BOTTOM",
                "params": {"face_s": _p(-950.0, "DERIVED"), "r": _p(0.0), "theta": _p(th, "READ", src=["r:1"]),
                           "flange_outer_diameter": _p(200.0, "STANDARD")}}
    comps = [head, ax("L2", 30.0), ax("L4", 200.0)]
    _declash(comps, _Stub())
    assert _clashes(comps) == []
    for c in comps[1:]:
        r = c["params"]["r"]
        assert r["b"] == "INFERRED" and r["grade"] == "D" and r["v"] > 0
        assert r["rule"] == "NOZ.AXIAL_OFF_AXIS_BY_ORIENTATION@1" and r["src"] == ["r:1"]


# ------------------------------------------------------------------ HOLD sí se predice
def test_un_campo_en_hold_si_se_predice():
    em = readings_to_em(_rd(), EQ).model
    n = em.nozzles[0]
    n.orientation = S.Angle(value=None, value_state=S.ValueState.HOLD)
    path = f"nozzles[{n.key}].orientation"
    p = Proposal(path, 123.0, "deg", Grade.D, "REV.CARRY_FORWARD@1", Scope.PUBLIC, ["r:x"], "herencia")
    _rep, em2 = ENG.infer(em, None, extra=[p])
    o = S.get_path(em2, path)
    assert o.value == 123.0 and o.method == S.Method.INFERRED and o.value_state is None

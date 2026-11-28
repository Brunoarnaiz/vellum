"""Tests del resolutor de huecos (ga2model.resolve.gap_resolver): las reglas de lecturas cruzadas que
gaps.py propone al motor de inferencia."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

from vellum.core.contrato.capas import model_sha256, validate_model
from vellum.fase03_inferencia.resolutor.gap_resolver import adiff, resolve

ROOT = Path(__file__).resolve().parents[2]
# JSON crudos reales del contrato: fuera de git (VELLUM_DATOS/contratos/reales); sin ellos estos tests se omiten
REALES = Path(os.environ.get("VELLUM_DATOS") or ROOT / "data") / "contratos" / "reales"


def _real_lecturas(name: str) -> dict:
    f = REALES / f"{name}.lecturas.json"
    if not f.exists():
        pytest.skip(f"sin ejemplos reales en {REALES} (VELLUM_DATOS)")
    return json.loads(f.read_text(encoding="utf-8"))
EQ = {"BF-C-0001": {"equipment_class": "COLUMN", "support_type": "SKIRT", "profile_id": "STATIC_VESSEL"},
      "80V01": {"equipment_class": "HORIZONTAL_VESSEL", "support_type": "SADDLES", "profile_id": "STATIC_VESSEL"},
      "62T02": {"equipment_class": "TANK", "support_type": "FLAT_BOTTOM_ANCHORED", "profile_id": "STATIC_TANK"}}
DOC = "doc-ga"


# ---------------------------------------------------------------- lecturas sintéticas
class Doc:
    def __init__(self, tag="T-1", rev=1, cls="COLUMN", data_alert=False):
        self.n = 0
        self.d = {"schema": "ga2model.readings/1.0", "job_id": "job", "tag": tag, "rev": rev,
                  "profile_id": "STATIC_VESSEL", "class_seen": cls,
                  "extractor": {"kind": "DETERMINISTIC", "version": "t", "model": None, "preproc_version": "v1"},
                  "documents": [{"doc_id": DOC, "doc_type": "GA", "rev": rev, "data_alert": data_alert}],
                  "readings": []}
        self.add("EQUIPMENT", "EQUIPMENT", "tag", text=tag, method="FILENAME")

    def add(self, entity, key, field, value=None, text=None, unit=None, datum=None, note=None, method="PDF_TEXT",
            state="VALUE", alert=False):
        self.n += 1
        self.d["readings"].append({
            "rid": f"r:{self.d['tag'].replace('-', '')}{self.d['rev']}x{self.n:04d}", "entity": entity, "key": key,
            "field": field, "raw": str(value if value is not None else text), "value": value, "text": text,
            "unit": unit, "state": state, "datum": datum, "method": method, "doc_id": DOC,
            "page_id": f"{DOC}_p001_v1", "preproc_version": "v1", "bbox": [0, 0, 1, 1], "ref": f"s{self.n}",
            "ref_type": "SPAN", "row": None, "col": None, "conf": 0.9, "data_alert": alert, "note": note})
        return self

    def nozzle(self, mark, size=4, rating=150, elevation=None, orientation=None, projection=None, service="PROCESS"):
        self.add("NOZZLE", mark, "mark", text=mark)
        if size is not None:
            self.add("NOZZLE", mark, "size", size, unit="in")
        if rating is not None:
            self.add("NOZZLE", mark, "rating", rating, unit="#")
        if elevation is not None:
            self.add("NOZZLE", mark, "elevation", elevation, unit="mm", datum="BTL")
        if orientation is not None:
            self.add("NOZZLE", mark, "orientation", orientation, unit="deg", datum="NORTE_HORARIO")
        if projection is not None:
            self.add("NOZZLE", mark, "projection", projection, unit="mm")
        if service:
            self.add("NOZZLE", mark, "service", text=service)
        return self

    def plan(self, key="PLAN-p001-1", cx=500.0, cy=500.0, radius=100.0, zero=0.0, sense="CW"):
        for f, v in (("plan_center_x", cx), ("plan_center_y", cy), ("plan_radius", radius), ("plan_zero_angle", zero)):
            self.add("DRAWING", key, f, v)
        self.add("DRAWING", key, "plan_sense", text=sense)
        return self

    def at(self, mark, x, y, key="PLAN-p001-1"):
        self.add("NOZZLE", mark, "plan_x", x, note=f"posición en {key}")
        self.add("NOZZLE", mark, "plan_y", y, note=f"posición en {key}")
        return self


def column(rev=1) -> Doc:
    d = Doc(rev=rev)
    d.add("SHELL", "SHELL", "inner_diameter", 2000.0, unit="mm")
    d.add("SHELL", "SHELL", "tangent_length", 20000.0, unit="mm")
    d.add("HEAD", "TOP", "type", text="ELLIPSOIDAL_2_1")
    d.add("HEAD", "BOTTOM", "type", text="ELLIPSOIDAL_2_1")
    d.add("SUPPORT", "SKIRT", "type", text="SKIRT")
    d.add("DESIGN_DATA", "DESIGN", "design_pressure", 10.0, unit="barg")
    d.add("DESIGN_DATA", "DESIGN", "design_temperature", 150.0, unit="°C")
    return d


EQ_COL = {"equipment_class": "COLUMN", "support_type": "SKIRT", "profile_id": "STATIC_VESSEL"}


def noz(model, mark):
    return next(c for c in model["components"] if c["id"] == f"NOZZLE:{mark}")


# ---------------------------------------------------------------- ejemplos reales del contrato
@pytest.mark.parametrize("name", ["BF-C-0001_rev2", "80V01_rev1", "62T02_rev1"])
def test_ejemplos_reales_dan_definitivo_valido(name):
    rd = _real_lecturas(name)
    m = resolve(rd, EQ[rd["tag"]], "ex-1", as_of="2026-11-26T00:00:00Z")
    assert validate_model(m, rd) == []


@pytest.mark.parametrize("name", ["BF-C-0001_rev2", "80V01_rev1"])
def test_no_pisa_lo_leido(name):
    rd = _real_lecturas(name)
    by = {r["rid"]: r for r in rd["readings"]}
    m = resolve(rd, EQ[rd["tag"]], "ex-1", as_of="2026-11-26T00:00:00Z")
    checked = 0
    for c in m["components"]:
        if c["type"] != "NOZZLE":
            continue
        p = c["params"]
        for k, f in (("nps", "size"), ("rating_class", "rating")):
            if p[k]["b"] == "READ":
                vals = {by[s]["value"] for s in p[k]["src"]}
                assert float(p[k]["v"]) in {float(v) for v in vals}
                checked += 1
    assert checked > 10


def test_hash_estable():
    rd = _real_lecturas("80V01_rev1")
    a = resolve(rd, EQ["80V01"], "ex-1", as_of="2026-11-26T00:00:00Z")
    b = resolve(copy.deepcopy(rd), EQ["80V01"], "ex-1", as_of="2026-11-26T00:00:00Z")
    assert model_sha256(a) == model_sha256(b)


# ---------------------------------------------------------------- orientación desde la planta
@pytest.mark.parametrize("sense,zero,x,y,expected", [
    ("CW", 0.0, 600.0, 500.0, 90.0),     # a la derecha del centro, 0° arriba, horario → 90°
    ("CW", 0.0, 500.0, 400.0, 0.0),      # arriba (y de página hacia abajo)
    ("CCW", 0.0, 600.0, 500.0, 270.0),   # antihorario
    ("CW", 90.0, 500.0, 400.0, 270.0),   # el 0° del equipo está a la derecha de la página
])
def test_theta_desde_planta(sense, zero, x, y, expected):
    d = column().plan(zero=zero, sense=sense).nozzle("N1", elevation=5000.0).at("N1", x, y)
    m = resolve(d.d, EQ_COL, "ex-1")
    th = noz(m, "N1")["params"]["theta"]
    assert th["b"] == "INFERRED" and th["grade"] == "C" and th["rule"] == "NOZ.THETA_FROM_PLAN_POSITION@1"
    assert adiff(th["v"], expected) < 0.5
    assert validate_model(m, d.d) == []


def test_franja_descarta_etiqueta_de_otra_seccion():
    d = column().plan()
    # tres boquillas validadas (ángulo leído = calculado) entre 9000 y 12000 mm
    for mark, el, ang_, x, y in (("A1", 9000.0, 90.0, 600.0, 500.0), ("A2", 12000.0, 0.0, 500.0, 400.0),
                                 ("A3", 10000.0, 180.0, 500.0, 600.0)):
        d.nozzle(mark, elevation=el, orientation=ang_).at(mark, x, y)
    d.nozzle("M4", elevation=750.0).at("M4", 600.0, 500.0)      # cota fuera de la franja → etiqueta ajena
    d.nozzle("P1", elevation=10500.0).at("P1", 400.0, 500.0)    # dentro → se usa
    m = resolve(d.d, EQ_COL, "ex-1")
    assert noz(m, "M4")["params"]["theta"]["b"] == "DEFAULT"
    p1 = noz(m, "P1")["params"]["theta"]
    assert p1["rule"] == "NOZ.THETA_FROM_PLAN_POSITION@1" and adiff(p1["v"], 270.0) < 0.5


def test_marca_ambigua_no_se_usa():
    d = column().plan().nozzle("N1", elevation=5000.0).at("N1", 600.0, 500.0).at("N1", 400.0, 500.0)
    m = resolve(d.d, EQ_COL, "ex-1")
    assert noz(m, "N1")["params"]["theta"]["b"] == "DEFAULT"


# ---------------------------------------------------------------- herencia entre revisiones
def test_hereda_de_la_otra_revision_con_evidencia():
    r1 = column(rev=1).nozzle("N1", size=6, rating=300, elevation=4200.0, orientation=45.0)
    r2 = column(rev=2).nozzle("N1", size=None, rating=None, elevation=None, orientation=None)
    m = resolve(r2.d, EQ_COL, "ex-2", other=r1.d)
    p = noz(m, "N1")["params"]
    for k, v in (("nps", 6.0), ("rating_class", 300.0), ("s", 4200.0), ("theta", 45.0)):
        assert p[k]["b"] == "INFERRED" and p[k]["grade"] == "D" and p[k]["rule"] == "REV.CARRY_FORWARD@1", k
        assert float(p[k]["v"]) == v
        assert p[k]["ev"]["doc_id"] == DOC
    assert validate_model(m, r2.d) == []


def test_herencia_confirmada_por_la_planta_sube_a_grado_c():
    r1 = column(rev=1).nozzle("N1", elevation=4200.0, orientation=92.0)
    r2 = column(rev=2).plan().nozzle("N1", elevation=4200.0).at("N1", 600.0, 500.0)
    th = noz(resolve(r2.d, EQ_COL, "ex-2", other=r1.d), "N1")["params"]["theta"]
    assert th["rule"] == "REV.CARRY_FORWARD_CONFIRMED_BY_PLAN@1" and th["grade"] == "C" and th["v"] == 92.0


# ---------------------------------------------------------------- otras reglas
def test_conflicto_se_reconcilia_sin_perder_la_alternativa():
    d = column().nozzle("N1", elevation=5000.0)
    d.add("NOZZLE", "N1", "elevation", 5100.0, unit="mm", datum="BTL")
    d.add("NOZZLE", "N1", "elevation", 5000.0, unit="mm", datum="BTL")
    p = noz(resolve(d.d, EQ_COL, "ex-1"), "N1")["params"]["s"]
    assert p["b"] == "RECONCILED" and p["v"] == 5000.0 and p["alt"][0]["v"] == 5100.0


def test_espesor_por_ug27_y_clase_minima():
    d = column().nozzle("N1", rating=None, elevation=3000.0)
    m = resolve(d.d, EQ_COL, "ex-1")
    t = m["components"][0]["params"]["thickness"]
    assert t["rule"] == "DES.SHELL_T_UG27@1" and t["grade"] == "C" and 8 <= t["v"] <= 16
    rc = noz(m, "N1")["params"]["rating_class"]
    assert rc["rule"] == "NOZ.MIN_CLASS@1" and rc["v"] >= 150


def test_tanque_api650_bridas_clase_150():
    d = Doc(tag="TK-1", cls="TANK")
    d.d["profile_id"] = "STATIC_TANK"
    d.add("DESIGN_DATA", "DESIGN", "code", text="API 650")
    d.add("HEAD", "ROOF", "type", text="CONE_ROOF")
    d.nozzle("N1", rating=None, elevation=1000.0).nozzle("N2", elevation=2000.0).nozzle("N3", elevation=9000.0)
    m = resolve(d.d, {"equipment_class": "TANK", "support_type": "FLAT_BOTTOM_ANCHORED", "profile_id": "STATIC_TANK"},
                "ex-1")
    rc = noz(m, "N1")["params"]["rating_class"]
    assert rc["b"] == "STANDARD" and rc["v"] == 150.0 and rc["rule"] == "STD.API650_FLANGES_CLASS_150@1"
    assert validate_model(m, d.d) == []


def test_boquilla_en_fondo_por_debajo_del_vertice_sale_del_eje():
    d = column().nozzle("V1", elevation=20300.0)   # TL 20000, fondo 2:1 de 500 mm: la cara cae dentro del fondo
    p = noz(resolve(d.d, EQ_COL, "ex-1"), "V1")
    assert p["mount"] == "AXIAL" and p["params"]["r"]["rule"] == "NOZ.AXIAL_R_FROM_FACE_ELEVATION@1"
    assert 0 < p["params"]["r"]["v"] < 1000


def test_data_alert_se_hereda():
    d = column().nozzle("N1", elevation=None)
    d.add("NOZZLE", "N1", "elevation", 3000.0, unit="mm", datum="BTL", method="OCR", alert=True)
    m = resolve(d.d, EQ_COL, "ex-1")
    assert noz(m, "N1")["params"]["s"].get("data_alert") is True
    assert any(i["code"] == "DATA_ALERT" and i["component"] == "NOZZLE:N1" for i in m["issues"])
    assert validate_model(m, d.d) == []


# ---------------------------------------------------------------- filas del worker

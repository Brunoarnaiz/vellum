"""Validación con lecturas cruzadas y las 6 silver de la ingesta (ga2model.resolve.gaps y silver_context).

Sobre los JSON crudos reales del contrato (VELLUM_DATOS/contratos/reales) con filas silver sintéticas: el maestro de
equipos manda en clase y soporte, los huecos se rellenan con base y lecturas citables, la herencia gana a un mínimo,
las celdas de la tabla de boquillas y los ángulos de la planta entran con su evidencia (``ev``) y las boquillas que
el extractor no leyó se recuperan de la tabla y de la revisión anterior.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

from vellum.core.contrato import esquema as S
from vellum.core.contrato.capas import all_params, validate_model
from vellum.core.contrato.capas.compat import to_equipment_model
from vellum.fase03_inferencia.reglas.base import Grade, Proposal, Scope
from vellum.fase03_inferencia.reglas.motor import _best
from vellum.fase03_inferencia import tablas as SV
from vellum.fase03_inferencia.resolutor.a_to_em import readings_to_em
from vellum.fase03_inferencia.resolutor.proceso import resolve
from vellum.core.contrato.capas.desglose import extracted_fields_row
from vellum.fase03_inferencia.resolutor.contexto_silver import SilverContext

ROOT = Path(__file__).resolve().parents[2]
# JSON crudos reales del contrato: fuera de git (VELLUM_DATOS/contratos/reales); sin ellos estos tests se omiten
REALES = Path(os.environ.get("VELLUM_DATOS") or ROOT / "data") / "contratos" / "reales"


def _real_lecturas(name: str) -> dict:
    f = REALES / f"{name}.lecturas.json"
    if not f.exists():
        pytest.skip(f"sin ejemplos reales en {REALES} (VELLUM_DATOS)")
    return json.loads(f.read_text(encoding="utf-8"))
AS_OF = "2026-11-26T12:00:00Z"
EQ = {"80V01": {"equipment_id": "eq-80", "tag": "80V01", "equipment_class": "HORIZONTAL_VESSEL",
                "support_type": "SADDLES"},
      "BF-C-0001": {"equipment_id": "eq-bf", "tag": "BF-C-0001", "equipment_class": "COLUMN", "support_type": "SKIRT"}}


def _rd(name: str) -> dict:
    return _real_lecturas(name)


def _add(doc: dict, entity: str, key: str, field: str, value=None, raw=None) -> dict:
    r = copy.deepcopy(next(x for x in doc["readings"] if x["entity"] == "EQUIPMENT"))
    r.update(rid=f"r:t{len(doc['readings']):05d}", entity=entity, key=key, field=field, value=value,
             raw=raw if raw is not None else str(value), text=raw, unit=None, state="VALUE", data_alert=False)
    doc["readings"].append(r)
    return r


def _param(model: dict, cid: str, k: str) -> dict:
    return next(c for c in model["components"] if c["id"] == cid)["params"][k]


# ------------------------------------------------------------------ maestro de equipos
def test_silletas_de_transporte_no_son_el_soporte():
    d = _rd("BF-C-0001_rev2")
    _add(d, "SUPPORT", "SADDLE-1", "type", raw="Fabrication Weight + Transport Saddles + transport appurtenances")
    res = readings_to_em(d, EQ["BF-C-0001"])
    assert res.model.support.type.value == S.SupportType.SKIRT and res.model.support.saddles is None
    assert any("SADDLE-1" in i["message"] and "transport" in i["message"].lower() for i in res.issues)


def test_weld_leg_de_una_nota_no_es_un_soporte_aunque_no_haya_maestro():
    d = _rd("80V01_rev1")
    _add(d, "SUPPORT", "LEGS", "type", raw="For info: Throat thickness (a)= 0.7 x weld leg (z)")
    res = readings_to_em(d)
    assert res.model.support.type.value == S.SupportType.SADDLES and res.model.support.legs is None


def test_la_clase_del_maestro_manda_sobre_la_vista():
    d = _rd("80V01_rev1")
    d["class_seen"] = "COLUMN"  # como lo vio el extractor en los 20 reales
    assert readings_to_em(d).model.equipment_type.value == S.EquipmentType.COLUMN
    assert readings_to_em(d, EQ["80V01"]).model.equipment_type.value == S.EquipmentType.HORIZONTAL_VESSEL


# ------------------------------------------------------------------ huecos (lecturas cruzadas)
@pytest.mark.parametrize("name", ["80V01_rev1", "BF-C-0001_rev2"])
def test_los_huecos_salen_con_base_y_lecturas_citables(name):
    d = _rd(name)
    eq = EQ[d["tag"]]
    solo = resolve(d, as_of=AS_OF, equipment=eq, gaps=False)
    con = resolve(d, as_of=AS_OF, equipment=eq, gaps=True)
    assert con.errors == [], con.errors[:3]

    def defaults(m):
        return sum(1 for _c, _k, p in all_params(m) if p.get("b") == "DEFAULT")
    assert defaults(con.model) <= defaults(solo.model)
    if name == "80V01_rev1":  # BF-C-0001 rev2 ya trae casi todo leído en el ejemplo del contrato
        assert defaults(con.model) < defaults(solo.model)
    for cid, k, p in all_params(con.model):
        if p.get("b") in ("INFERRED", "DERIVED") and str(p.get("rule") or "").startswith(("DES.", "SUP.SKIRT_H")):
            assert p.get("src"), f"{cid}.{k} sin src"


def test_la_herencia_gana_a_un_minimo_y_pierde_ante_una_tabla():
    def prop(rule, grade, scope=Scope.PUBLIC):
        return Proposal("nozzles[N1].rating", 1, None, grade, rule, scope, [], "")
    carry = prop("REV.CARRY_FORWARD@1", Grade.D, Scope.EQUIPMENT)
    assert _best([prop("NOZ.MIN_CLASS@1", Grade.C), carry])["nozzles[N1].rating"] is carry
    std = prop("STD.TABLE@1", Grade.B)
    assert _best([carry, std])["nozzles[N1].rating"] is std


# ------------------------------------------------------------------ silver
def _schedule(doc_id: str, page_id: str, rows: dict[str, dict[str, str]]) -> tuple[list[dict], list[dict]]:
    """Una tabla NOZZLE_SCHEDULE y sus celdas: rows = {marca: {rol: texto}}."""
    t = {"table_id": "t1", "doc_id": doc_id, "page_id": page_id, "table_kind_guess": "NOZZLE_SCHEDULE"}
    cells, n = [], 0
    for i, (mk, cols) in enumerate(rows.items(), 1):
        for role, text in {"MARK": mk, **cols}.items():
            n += 1
            num = None
            try:
                num = float(text.replace('"', "").replace("#", ""))
            except ValueError:
                pass
            cells.append({"cell_id": f"c{n}", "table_id": "t1", "doc_id": doc_id, "page_id": page_id,
                          "row_idx": i, "is_header": False, "column_role": role, "row_key": mk, "text": text,
                          "numeric_value": num, "bbox_pt": {"x0": 10.0 * n, "y0": 5.0, "x1": 10.0 * n + 8, "y1": 9.0}})
    return [t], cells


def _first_doc(d: dict) -> tuple[str, str]:
    doc_id = d["documents"][0]["doc_id"]
    return doc_id, f"{doc_id}_p001_v1"


def test_celda_de_la_tabla_rellena_con_su_evidencia():
    d = _rd("80V01_rev1")
    d["readings"] = [r for r in d["readings"] if not (r["entity"] == "NOZZLE" and r["key"] == "N1" and
                                                      r["field"] == "size")]
    doc_id, page_id = _first_doc(d)
    tables, cells = _schedule(doc_id, page_id, {"N1": {"SIZE": '18"', "RATING": "#150"}})
    ctx = SilverContext(tables=tables, cells=cells,
                        tiles=[{"page_id": page_id, "image_path": "tiles/t00.png",
                                "bbox_pt": {"x0": 0, "y0": 0, "x1": 500, "y1": 500}}])
    res = resolve(d, as_of=AS_OF, equipment=EQ["80V01"], silver=ctx)
    assert res.errors == [], res.errors[:3]
    p = _param(res.model, "NOZZLE:N1", "nps")
    assert p["v"] == 18.0 and p["rule"] == "SILVER.NOZZLE_SCHEDULE_CELL@1" and p["b"] == "DERIVED"
    assert p["ev"]["ref_type"] == "TABLE_CELL" and p["ev"]["ref"] == next(c["cell_id"] for c in cells
                                                                          if c["column_role"] == "SIZE")
    row = extracted_fields_row(res.model, d, json_id="j", source_table="VALIDATED", validated_extraction_id="j",
                               equipment_id="eq-80", created_at=AS_OF)
    f = next(x for x in row["fields"] if x["field_path"] == "NOZZLE:N1.nps")
    assert f["source_ref"] == p["ev"]["ref"] and f["value_origin"] == "INFERENCE"
    assert ctx.tile_for(page_id, p["ev"]["bbox"]) == "tiles/t00.png"


def test_boquillas_que_el_extractor_no_leyo_salen_de_la_tabla_y_de_la_revision_anterior():
    full = _rd("80V01_rev1")
    prev = to_equipment_model(resolve(full, as_of=AS_OF, equipment=EQ["80V01"]).model, full)
    d = copy.deepcopy(full)
    d["rev"] = 2
    d["readings"] = [r for r in d["readings"] if not (r["entity"] == "NOZZLE" and r["key"] == "N2")]
    doc_id, page_id = _first_doc(d)
    tables, cells = _schedule(doc_id, page_id, {"N2": {"SIZE": '3"', "RATING": "#150"}})
    res = resolve(d, as_of=AS_OF, equipment=EQ["80V01"], prev=prev, silver=SilverContext(tables=tables, cells=cells))
    assert res.errors == [], res.errors[:3]
    assert any(c["id"] == "NOZZLE:N2" for c in res.model["components"])
    assert _param(res.model, "NOZZLE:N2", "nps")["v"] == 3.0
    assert any("no leyó 1 boquillas" in i["message"] and "N2" in i["message"] for i in res.model["issues"])


def test_angulo_escrito_junto_a_la_marca_en_la_planta():
    d = _rd("BF-C-0001_rev2")
    mk = "A1"
    d["readings"] = [r for r in d["readings"] if not (r["entity"] == "NOZZLE" and r["key"] == mk and
                                                      r["field"] in ("orientation", "plan_x", "plan_y"))]
    doc_id, page_id = _first_doc(d)
    span = {"doc_id": doc_id, "page_id": page_id, "is_visible": True, "font_size": 3.0}
    ctx = SilverContext(
        regions=[{"region_id": "g1", "doc_id": doc_id, "page_id": page_id, "region_type": "VIEW_PLAN",
                  "bbox_pt": {"x0": 0, "y0": 0, "x1": 400, "y1": 400}}],
        spans=[{**span, "span_id": "s1", "token_kind": "NOZZLE_MARK", "text": mk,
                "bbox_pt": {"x0": 100, "y0": 100, "x1": 108, "y1": 104}},
               {**span, "span_id": "s2", "token_kind": "ANGLE", "text": "292º", "numeric_value": 292.0,
                "bbox_pt": {"x0": 112, "y0": 100, "x1": 124, "y1": 104}}])
    res = resolve(d, as_of=AS_OF, equipment=EQ["BF-C-0001"], silver=ctx, gaps=False)
    p = _param(res.model, f"NOZZLE:{mk}", "theta")
    assert p["v"] == 292.0 and p["rule"] == "SILVER.PLAN_ANGLE_LABEL@1" and p["ev"]["ref"] == "s2"


def test_hojas_de_mala_calidad_avisan():
    d = _rd("BF-C-0001_rev2")
    doc_id, page_id = _first_doc(d)
    ctx = SilverContext(pages=[{"page_id": page_id, "doc_id": doc_id, "page_no": 1, "route": "OCR",
                                "text_quality": "RASTER_ONLY"}])
    res = resolve(d, as_of=AS_OF, equipment=EQ["BF-C-0001"], silver=ctx, gaps=False)
    assert any(i["code"] == "DATA_ALERT" and "OCR" in i["message"] for i in res.model["issues"])


def test_run_extraction_lee_las_6_silver_el_maestro_y_la_otra_revision(almacen):
    st = almacen
    r1 = _rd("80V01_rev1")
    r2 = copy.deepcopy(r1)
    r2["rev"] = 2
    doc_id, page_id = _first_doc(r1)
    tables, cells = _schedule(doc_id, page_id, {"N1": {"SIZE": '18"'}})
    with st.transaccion():      # en el orden de las claves foráneas (Postgres las hace cumplir)
        st.guardar("equipment", [EQ["80V01"]], "equipment_id")
        st.guardar("documents", [{"doc_id": d["doc_id"], "tag": "80V01", "equipment_id": "eq-80", "rev": d.get("rev")}
                                 for d in r1["documents"]], "doc_id")
        st.guardar("extractions", [
            {"extraction_id": "x1", "equipment_id": "eq-80", "tag": "80V01", "rev": 1, "status": "EXTRACTED",
             "created_at": "2026-11-26T10:00:00Z", "payload": r1},
            {"extraction_id": "x2", "equipment_id": "eq-80", "tag": "80V01", "rev": 2, "status": "EXTRACTED",
             "created_at": "2026-11-26T10:00:00Z", "payload": r2}], "extraction_id")
        st.guardar("pages", [{"page_id": page_id, "doc_id": doc_id, "page_no": 1, "route": "PDF_TEXT",
                              "text_quality": "TEXT_OK", "preproc_version": "v1"}], "page_id")
        st.guardar("detected_tables", tables, "table_id")
        st.guardar("table_cells", cells, "cell_id")
        st.guardar("page_tiles", [{"tile_id": "tile-1", "page_id": page_id, "doc_id": doc_id, "image_path": "t.png",
                                   "bbox_pt": {"x0": 0, "y0": 0, "x1": 1, "y1": 1}}], "tile_id")
    x1 = st.leer("extractions", igual={"extraction_id": "x1"})[0]
    assert SV.other_revision(st, x1, 1)["rev"] == 2
    res, vrow, frow = SV.run_extraction(st, "x1", write=True, now=AS_OF)
    assert res.errors == [] and vrow["status"] == "VALIDATED"
    c = res.silver.counts()
    assert c["pages"] == 1 and c["detected_tables"] == 1 and c["table_cells"] == len(cells) and c["page_tiles"] == 1
    assert st.leer("extractions", igual={"extraction_id": "x1"})[0]["status"] == "INFERRED"
    assert st.leer("validated_extractions")[0]["json_sha256"] == res.model_sha256


def test_proyeccion_menor_que_el_radio_se_mide_desde_la_virola():
    d = _rd("BF-C-0001_rev2")
    mk = next(r["key"] for r in d["readings"] if r["entity"] == "NOZZLE" and r["field"] == "projection"
              and any(x["entity"] == "NOZZLE" and x["key"] == r["key"] and x["field"] == "elevation"
                      and 1000 < float(x["value"] or 0) < 30000 for x in d["readings"]))
    for r in d["readings"]:
        if r["entity"] == "NOZZLE" and r["key"] == mk and r["field"] == "projection":
            r.update(value=300.0, raw="300", datum=None)
    res = resolve(d, as_of=AS_OF, equipment=EQ["BF-C-0001"], gaps=False)
    p = _param(res.model, f"NOZZLE:{mk}", "face_distance")
    assert p["rule"] == "NOZ.PROJECTION_FROM_SHELL_OD@1" and p["b"] == "DERIVED" and p["v"] > 300 + 900
    assert validate_model(res.model, d) == []

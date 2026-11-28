"""Contrato de dos capas: esquemas, ejemplos, reglas, desglose a extracted_fields, hashes y compatibilidad
canónico → EquipmentModel.

Viene de hack-tc03: tests/test_contract_layers.py (sin el comprobador de docs/contratos ni los dos tests que
necesitan el motor IFC). Los ejemplos reales se leen de VELLUM_DATOS/contratos/reales; sin ellos se omiten."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

from vellum.core.contrato import esquema as S
from vellum.core.contrato.capas import (MODEL_SCHEMA, READINGS_SCHEMA, _validator, model_sha256, readings_sha256,
                               validate_model, validate_readings)
from vellum.core.contrato.capas.compat import projection_losses, to_equipment_model
from vellum.core.contrato.capas.lecturas import required_missing
from vellum.core.contrato.capas.desglose import (EXTRACTED_FIELDS_COLUMNS, MODIFIED_EXTRACTIONS_COLUMNS, apply_modification,
                                      model_required_missing, to_extracted_fields)

ROOT = Path(__file__).resolve().parents[2]
FICTICIOS = ROOT / "contracts" / "ejemplos"
# Ejemplos sacados de planos reales: fuera de git (VELLUM_DATOS, por defecto data/), en contratos/reales/
REALES_DIR = Path(os.environ.get("VELLUM_DATOS") or ROOT / "data") / "contratos" / "reales"
PAIRS = [FICTICIOS / "EJ-V-0001_rev1"] + sorted(p.with_name(p.name.replace(".modelo.json", ""))
                                               for p in REALES_DIR.glob("*.modelo.json"))
REALES = [p for p in PAIRS if p.parent == REALES_DIR]
con_reales = pytest.mark.skipif(not REALES, reason=f"sin ejemplos reales en {REALES_DIR} (VELLUM_DATOS)")
REQ = {  # supabase/migrations (datos iniciales): required_fields por perfil
    "STATIC_VESSEL": ["EQUIPMENT.tag", "SHELL.inner_diameter", "SHELL.tangent_length", "HEAD:min2", "HEAD.type",
                      "SUPPORT.type", "SUPPORT.height", "NOZZLE:min3", "NOZZLE.size", "NOZZLE.rating",
                      "NOZZLE.elevation", "NOZZLE.orientation"],
    "STATIC_TANK": ["EQUIPMENT.tag", "SHELL.inner_diameter", "SHELL.height", "HEAD:min1", "HEAD.type", "SUPPORT.type",
                    "NOZZLE:min3", "NOZZLE.size", "NOZZLE.rating", "NOZZLE.elevation", "NOZZLE.orientation"],
}


def load(p: Path):
    return json.loads(p.with_name(p.name + ".lecturas.json").read_text(encoding="utf-8")), json.loads(p.with_name(p.name + ".modelo.json").read_text(encoding="utf-8"))


def test_esquemas_validos():
    _validator(READINGS_SCHEMA)
    _validator(MODEL_SCHEMA)


@pytest.mark.parametrize("p", PAIRS, ids=lambda p: p.name)
def test_ejemplos_validos_y_coherentes(p):
    r, m = load(p)
    assert validate_readings(r) == []
    assert validate_model(m, r) == []


def test_ejemplo_cartesiano_de_bruno():
    m = json.loads((FICTICIOS / "EJ-K-0001_rev0.modelo.json").read_text(encoding="utf-8"))
    assert validate_model(m) == []


@con_reales
def test_hay_columna_horizontal_y_tanque():
    clases = {load(p)[1]["equipment"]["class"] for p in REALES}
    assert clases == {"COLUMN", "HORIZONTAL_VESSEL", "TANK"}


# ------------------------------------------------------------------ reglas de la capa A
def _reading(**kw):
    r, _ = load(PAIRS[0])
    d = copy.deepcopy(r)
    base = next(x for x in d["readings"] if x["ref_type"] == "TABLE_CELL" and x["state"] == "VALUE")
    base.update(kw)
    return d, base


@pytest.mark.parametrize("cambio, motivo", [
    (dict(row=None), "TABLE_CELL sin fila"),
    (dict(value=None, text=None), "VALUE sin valor"),
    (dict(state="HOLD"), "HOLD con valor"),
    (dict(state="NOT_OBSERVED"), "NOT_OBSERVED con valor"),
    (dict(method="OCR", data_alert=False), "OCR sin data_alert"),
    (dict(method="VISION", data_alert=False), "visión sin data_alert"),
    (dict(page_id=None), "cita sin página"),
    (dict(ref_type="SPAN", row=2, col=3), "fila y columna en una cita que no es de celda"),
])
def test_capa_a_rechaza(cambio, motivo):
    d, _ = _reading(**cambio)
    assert validate_readings(d), motivo


def test_extractor_determinista_no_ve():
    """El extractor es solo determinista: ninguna lectura por visión, y sin modelo."""
    d, base = _reading()
    d["extractor"] = {"kind": "DETERMINISTIC", "version": "det-rules-v1", "model": None, "preproc_version": "v1"}
    for x in d["readings"]:
        if x["method"] == "VISION":
            x["method"] = "PDF_TEXT"
    assert validate_readings(d) == []
    base.update(method="VISION", data_alert=True)
    assert validate_readings(d)
    d["extractor"]["kind"] = "LLM"
    assert validate_readings(d), "el extractor LLM ya no existe"


# ------------------------------------------------------------------ reglas de la capa B
def _model():
    r, m = load(PAIRS[0])
    return r, copy.deepcopy(m)


def _param(m, cid, name):
    return next(c for c in m["components"] if c["id"] == cid)["params"][name]


def test_capa_b_grado_coherente_con_la_base():
    r, m = _model()
    p = _param(m, "HEAD:TOP", "depth")          # DERIVED
    p["grade"] = "A"
    assert validate_model(m, r) == []
    p["grade"] = "C"
    assert validate_model(m, r)


def test_capa_b_intervalo_exige_grado():
    r, m = _model()
    p = _param(m, "HEAD:TOP", "depth")
    p.pop("grade", None)
    p["p05"] = 390.0
    assert validate_model(m, r)


def test_capa_b_hereda_data_alert():
    r, m = _model()
    _param(m, "NOZZLE:N1", "theta").pop("data_alert")
    assert any("data_alert" in e for e in validate_model(m, r))


def test_capa_b_default_sin_aviso():
    r, m = _model()
    m["issues"] = [i for i in m["issues"] if i.get("component") != "PLATFORM:P1"]
    assert any("sin aviso" in e for e in validate_model(m, r))


# ------------------------------------------------------------------ tablas: extracted_fields, cambios, obligatorios
@pytest.mark.parametrize("p", PAIRS, ids=lambda p: p.name)
def test_desglose_del_definitivo_en_extracted_fields(p):
    r, m = load(p)
    rows = to_extracted_fields(m, r, "vx-1", "2026-11-26T00:00:00Z")
    n_params = sum(len(c["params"]) + 1 for c in m["components"]) + len(m["frame"]["world"]) + \
        sum(len(g) for g in m["attributes"].values())
    assert len(rows) == n_params
    assert all(list(row) == EXTRACTED_FIELDS_COLUMNS for row in rows) and len(EXTRACTED_FIELDS_COLUMNS) == 28
    assert len({row["field_id"] for row in rows}) == len(rows)
    by = {row["field_path"]: row for row in rows}
    assert {row["value_origin"] for row in rows} <= {"EXTRACTOR", "INFERENCE", "ENGINEER"}
    # un valor leído trae la evidencia de su lectura (visor); uno de norma no trae evidencia de plano
    noz = next(c for c in m["components"] if c["type"] == "NOZZLE")
    leido, norma = by[f"{noz['id']}.nps"], by[f"{noz['id']}.flange_outer_diameter"]
    assert leido["value_origin"] == "EXTRACTOR" and leido["source_doc_id"] and leido["unit"] == "in"
    assert norma["value_origin"] == "INFERENCE" and norma["unit"] == "mm"
    assert by[f"{noz['id']}.kind"]["value_text"] == noz["kind"]
    # lo no garantizado, por defecto o en conflicto se ve en validation_status
    for row in rows:
        if row["validation_status"] == "OK":
            assert "no garantizado" not in (row["validation_note"] or "")


@con_reales
def test_cambio_del_ingeniero():
    r, m = load(REALES_DIR / "80V01_rev1")
    nueva, filas = apply_modification(
        m, [{"field_path": "NOZZLE:N1.theta", "change_type": "UPDATE", "value_after": 90.0},
            {"field_path": "SUPPORT:SADDLE-1.contact_angle", "change_type": "UPDATE", "value_after": 150.0}],
        modification_id="mod-1", validated_extraction_id="vx-1", instruction="N1 a 90° y silla 1 a 150° de contacto",
        modified_by="ingeniero@empresa", modified_at="2026-11-26T18:00:00Z", chatbot_model="databricks-claude-sonnet-5-5")
    assert m["components"] != nueva["components"]                       # el original no se toca
    assert validate_model(nueva, r) == []
    p = next(c for c in nueva["components"] if c["id"] == "NOZZLE:N1")["params"]["theta"]
    assert p["v"] == 90.0 and p["b"] == "HUMAN" and p["src"][0].startswith("chg:") and p["alt"][0]["v"] == 0.0
    assert not any(i.get("component") == "SUPPORT:SADDLE-1" and i.get("param") == "contact_angle" for i in nueva["issues"])
    assert len(filas) == 2 and all(list(f) == MODIFIED_EXTRACTIONS_COLUMNS for f in filas)
    assert filas[0]["value_before"] == "0.0" and filas[0]["value_after"] == "90.0" and filas[0]["unit"] == "deg"
    assert filas[0]["json_sha256"] == model_sha256(nueva) == filas[1]["json_sha256"]
    rows = {x["field_path"]: x for x in to_extracted_fields(nueva, r, "vx-1", "t",
                                                           {f["change_id"]: f["modification_id"] for f in filas})}
    assert rows["NOZZLE:N1.theta"]["value_origin"] == "ENGINEER" and rows["NOZZLE:N1.theta"]["modification_id"] == "mod-1"
    with pytest.raises(ValueError):
        apply_modification(m, [{"field_path": "NOZZLE:N1.s", "change_type": "DELETE"}], modification_id="mod-2",
                           validated_extraction_id="vx-1", instruction="x", modified_by="u", modified_at="t")
    with pytest.raises(ValueError):
        apply_modification(m, [{"field_path": "NOZZLE:N1.theta", "change_type": "ADD", "value_after": 1.0}],
                           modification_id="mod-3", validated_extraction_id="vx-1", instruction="x", modified_by="u",
                           modified_at="t")


def test_obligatorios_sobre_lecturas_y_sobre_el_definitivo():
    for p in REALES:
        r, m = load(p)
        assert required_missing(r, REQ[r["profile_id"]]) == [], p.name
        assert model_required_missing(m, REQ[r["profile_id"]]) == [], p.name
    r, m = _model()
    for c in m["components"]:
        if c["type"] == "NOZZLE":
            c["params"]["theta"] = {"v": 0.0, "b": "DEFAULT", "rule": "DEFAULT.THETA@1", "conf": 0}
    assert any(x.startswith("NOZZLE:min3") for x in model_required_missing(m, REQ["STATIC_VESSEL"]))


@con_reales
def test_support_height_se_cumple_con_la_cota_de_la_base():
    """SUPPORT.height se cumple con SUPPORT.height, con axis_height (silletas) o con elevation_base (cota de la base
    del soporte, que con la TL inferior da la altura)."""
    r, _ = load(REALES[0])
    sin = copy.deepcopy(r)
    sin["readings"] = [x for x in sin["readings"] if not (x["entity"] == "SUPPORT" and x["field"] in
                                                            ("height", "axis_height", "elevation_base"))]
    assert "SUPPORT.height" in required_missing(sin, ["SUPPORT.height"])
    base = next(x for x in r["readings"] if x["entity"] == "SUPPORT")
    con = copy.deepcopy(sin)
    con["readings"].append({**copy.deepcopy(base), "field": "elevation_base", "value": -2500.0, "unit": "mm",
                            "state": "VALUE"})
    assert required_missing(con, ["SUPPORT.height"]) == []


# ------------------------------------------------------------------ hashes (D9)
@pytest.mark.parametrize("p", REALES, ids=lambda p: p.name)
def test_hash_de_lecturas_y_modelo(p):
    r, m = load(p)
    assert m["inputs"]["readings_sha256"] == readings_sha256(r)
    shuffled = json.loads(json.dumps(m, sort_keys=False))
    shuffled = dict(reversed(list(shuffled.items())))
    assert model_sha256(shuffled) == model_sha256(m)


# ------------------------------------------------------------------ compatibilidad con EquipmentModel
# (los que colocan las boquillas con el ensamblaje 3D y escriben el IFC van con el motor IFC, fase 04)
@con_reales
def test_compat_no_inventa_lo_que_falta():
    """Un canónico incompleto se proyecta con huecos (nada inventado): sin cota de arriba del faldón la altura queda
    vacía (no 0 − s_base), y sin norma de brida, o con norma nula, la boquilla se queda con el valor por defecto del
    contrato 1.1 (ASME como INFERRED, 0,8), no con ASME/PN con confianza 1."""
    r, m = load(REALES_DIR / "BF-C-0001_rev2")
    m = copy.deepcopy(m)
    sk = next(c for c in m["components"] if c["id"] == "SUPPORT:SKIRT")
    noz = [c for c in m["components"] if c["type"] == "NOZZLE"]
    assert len(noz) >= 2
    del sk["params"]["s_top"]
    noz[0]["params"]["rating_system"] = {**noz[0]["params"]["rating_system"], "v": None}
    del noz[1]["params"]["rating_system"]

    em = to_equipment_model(m, r)
    assert em.support.skirt.height.value is None
    for c in noz[:2]:
        n = next(x for x in em.nozzles if x.mark.value == c["id"].split(":", 1)[1])
        assert n.rating_system.value == "ASME" and n.rating_system.method == S.Method.INFERRED
        assert n.rating_system.confidence < 1.0
    otra = next(x for x in em.nozzles if x.mark.value == noz[2]["id"].split(":", 1)[1]) if len(noz) > 2 else None
    if otra is not None:   # las que sí traen la norma siguen como antes
        assert otra.rating_system.method == S.Method.COMPUTED and otra.rating_system.confidence == 1.0


@con_reales
def test_compat_declara_lo_que_pierde():
    r, m = load(REALES_DIR / "80V01_rev1")
    perdidas = projection_losses(m)
    assert any("K1.offset" in x for x in perdidas) and any("rectangular" in x for x in perdidas)


def test_compat_conserva_la_cita_tipada():
    r, m = load(PAIRS[0])
    em = to_equipment_model(m, r)
    refs = em.nozzles[0].size.source.refs
    assert refs and refs[0].ref_type.value == "TABLE_CELL" and refs[0].row is not None

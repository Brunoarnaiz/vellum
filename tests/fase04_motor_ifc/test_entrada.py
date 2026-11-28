"""Entrada del motor: capa B y EquipmentModel 1.x, enriquecimiento con equipment y processing_profiles, y lectura de
una versión del almacén solo si su hash cuadra.

Viene de hack-tc03: casos de ``tests/test_ifc_tables_inspector.py`` (``extraction_row_to_equipment``, enriquecimiento,
ejemplos del contrato), ``tests/test_contract_layers.py`` (``compat`` coloca las boquillas como el canónico) y la
comprobación de hash de ``tests/test_ifc_queue_worker.py`` (sin la cola).
"""
import copy
import json
import math

import numpy as np
import pytest

from vellum.core.almacen import AlmacenLocal
from vellum.core.contrato import capas
from vellum.core.contrato import esquema as S
from vellum.core.contrato.capas.compat import projection_losses, to_equipment_model
from vellum.fase04_motor_ifc.entrada import (JobError, checked_payload, enrich_equipment_from_bronze,
                                             extraction_row_to_equipment, extraction_row_to_equipment_with_template,
                                             leer_metadatos, leer_version, load_equipment_payload)
from vellum.fase04_motor_ifc.geometria import build_assembly


def test_extraction_row_to_equipment(vessel, tmp_path):
    jstr = vessel.model_dump_json()
    assert extraction_row_to_equipment({"extraction_id": "EXT-1", "payload": jstr}).tag_value == vessel.tag_value
    assert extraction_row_to_equipment({"payload": json.loads(jstr)}).tag_value == vessel.tag_value
    jfile = tmp_path / "v101.json"
    jfile.write_text(jstr, encoding="utf-8")
    assert extraction_row_to_equipment({"payload": None, "json_path": str(jfile)}).tag_value == vessel.tag_value
    with pytest.raises(ValueError):
        extraction_row_to_equipment({"payload": None})


@pytest.mark.parametrize("name, template", [
    ("EJ-V-0001_rev1", "vessel"),       # recipiente vertical
    ("EJ-K-0001_rev0", "rotating"),     # compresor (cartesianas)
])
def test_canonical_examples_load(ejemplo, name, template):
    payload = ejemplo(f"{name}.modelo")
    assert capas.validate_model(payload) == [], f"{name} no cumple el esquema de la capa B"
    model, tpl = extraction_row_to_equipment_with_template({"payload": json.dumps(payload)})
    assert tpl == template
    assert model.tag_value == payload["equipment"]["tag"] and model.rev == str(payload["equipment"]["rev"])


def _face(c, horizontal):
    p = c["params"]
    s, th, off, fd = p["s"]["v"], math.radians(p["theta"]["v"]), p["offset"]["v"], p["face_distance"]["v"]
    if horizontal:   # x = s, u = (0, −sinθ, cosθ), t = (0, −cosθ, −sinθ)
        a, u, t = np.array([1, 0, 0]), np.array([0, -math.sin(th), math.cos(th)]), np.array([0, -math.cos(th), -math.sin(th)])
    else:            # u = (sinθ, cosθ, 0), t = (cosθ, −sinθ, 0)
        a, u, t = np.array([0, 0, 1]), np.array([math.sin(th), math.cos(th), 0]), np.array([math.cos(th), -math.sin(th), 0])
    return s * a + off * t + fd * u, u


def test_compat_coloca_las_boquillas_como_el_canonico(ejemplo):
    r, m = ejemplo("EJ-V-0001_rev1.lecturas"), ejemplo("EJ-V-0001_rev1.modelo")
    asm = build_assembly(to_equipment_model(m, r), origin="btl")
    ports = {pt.mark: pt for pt in asm.ports}
    horizontal = m["frame"].get("axis") == "HORIZONTAL"
    lost = {loss.split(".")[0] for loss in projection_losses(m) if ".offset" in loss}
    n = 0
    for c in m["components"]:
        if c["type"] != "NOZZLE" or c["mount"] != "RADIAL" or c["id"] in lost:
            continue
        F, u = _face(c, horizontal)
        pt = ports[c["id"].split(":", 1)[1]]
        assert np.allclose(pt.position, F, atol=0.5), c["id"]
        assert np.allclose(pt.direction, u, atol=1e-3), c["id"]
        n += 1
    assert n > 0


def test_radial_offset_is_carried_over(ejemplo):
    """compat no copia el desplazamiento lateral de las radiales; la carga lo pasa a radial_offset."""
    m = ejemplo("EJ-V-0001_rev1.modelo")
    nz = next(c for c in m["components"] if c["type"] == "NOZZLE" and c.get("mount") == "RADIAL")
    nz["params"]["offset"] = {**nz["params"]["offset"], "v": 150.0}
    model, _ = load_equipment_payload(m)
    assert model.nozzle(nz["id"].split(":", 1)[1]).radial_offset.value == 150.0


def test_bronze_profile_enrichment_never_overwrites():
    raw = S.EquipmentModel(
        tag=S.text("X-900", confidence=0.95), rev="1",
        equipment_type=S.EquipmentTypeField(value=S.EquipmentType.OTHER, confidence=0.8),
        nozzles=[S.Nozzle(mark=S.text("N1"), size=S.nps(4), rating=S.integer(150), orientation=S.angle(90),
                          elevation=S.length(1000))],
    )
    enriched, tpl = enrich_equipment_from_bronze(
        raw, equipment_meta={"equipment_class": "UNKNOWN", "design_code": "EN_13445", "support_type": "SKIRT"},
        profile_meta={"profile_id": "GENERIC", "ifc_template": "generic_box"})
    assert tpl == "generic_box"
    assert enriched.design.code.value == "EN 13445"
    assert enriched.support.type.value == S.SupportType.SKIRT
    with_code = raw.model_copy(deep=True)
    with_code.design.code = S.text("API 650")
    enriched2, _ = enrich_equipment_from_bronze(with_code, equipment_meta={"design_code": "EN_13445"},
                                                profile_meta={"ifc_template": "generic_box"})
    assert enriched2.design.code.value == "API 650"
    _, tpl_turbina = enrich_equipment_from_bronze(raw, equipment_meta={"equipment_class": "TURBINE"})
    assert tpl_turbina == "rotating"


# ------------------------------------------------------------------ versiones en el almacén

@pytest.fixture
def db(tmp_path, ejemplo):
    db = AlmacenLocal(tmp_path / "almacen")
    modelo = ejemplo("EJ-V-0001_rev1.modelo")
    db.guardar("validated_extractions", [{
        "validated_extraction_id": "vx-1", "equipment_id": "EQ-1", "tag": "EJ-V-0001", "rev": 1,
        "profile_id": "STATIC_VESSEL", "payload": modelo, "json_sha256": capas.model_sha256(modelo),
        "status": "VALIDATED"}], "validated_extraction_id")
    mod = copy.deepcopy(modelo)
    mod["attributes"]["design"]["design_pressure"]["v"] = 12.5
    db.guardar("modified_extractions", [{
        "modification_id": "mx-1", "validated_extraction_id": "vx-1", "tag": "EJ-V-0001", "rev": 1, "payload": mod,
        "json_sha256": capas.model_sha256(mod), "modified_at": "2026-11-27T00:00:00+00:00"}], "modification_id")
    return db


def test_lee_validated_y_modified(db):
    v = leer_version(db, "VALIDATED", "vx-1")
    assert (v.json_id, v.validated_extraction_id, v.modification_id, v.equipment_id) == ("vx-1", "vx-1", None, "EQ-1")
    assert v.template == "vessel" and v.model.tag_value == "EJ-V-0001"
    m = leer_version(db, "MODIFIED", "mx-1")
    # equipment_id y profile_id de una MODIFIED salen de su JSON original
    assert (m.json_id, m.validated_extraction_id, m.equipment_id, m.profile_id) == ("mx-1", "vx-1", "EQ-1",
                                                                                    "STATIC_VESSEL")
    assert m.model.design.design_pressure.value == 12.5


def test_hash_que_no_cuadra_no_se_compila(db):
    with pytest.raises(JobError) as e:
        leer_version(db, "VALIDATED", "vx-1", json_sha256="otro")
    assert e.value.error_type == "HASH_MISMATCH" and not e.value.retryable
    # payload cambiado sin recalcular su hash
    fila = db.leer("validated_extractions", igual={"validated_extraction_id": "vx-1"})[0]
    fila["payload"]["attributes"]["design"]["design_pressure"]["v"] = 99.0
    db.actualizar("validated_extractions", [{"validated_extraction_id": "vx-1", "payload": fila["payload"]}],
                  "validated_extraction_id")
    with pytest.raises(JobError) as e:
        leer_version(db, "VALIDATED", "vx-1")
    assert e.value.error_type == "HASH_MISMATCH"


def test_version_que_no_existe(db):
    with pytest.raises(JobError) as e:
        leer_version(db, "MODIFIED", "no-existe")
    assert e.value.error_type == "NOT_FOUND"
    with pytest.raises(ValueError):
        leer_version(db, "OTRA", "vx-1")


def test_checked_payload_sin_capa_b_compara_solo_el_guardado():
    job = {"source_table": "VALIDATED", "json_id": "x", "json_sha256": "h"}
    assert checked_payload(job, {"payload": '{"a": 1}', "json_sha256": "h"}) == {"a": 1}
    with pytest.raises(JobError) as e:
        checked_payload(job, {"payload": "{roto", "json_sha256": "h"})
    assert e.value.error_type == "INVALID_JSON"
    with pytest.raises(JobError):
        checked_payload(job, None)


def test_metadatos_del_equipo_y_su_perfil(db):
    db.guardar("equipment", [{"equipment_id": "EQ-1", "tag": "EJ-V-0001", "profile_id": "STATIC_VESSEL"}],
               "equipment_id")
    eq, prof = leer_metadatos(db, equipment_id=None, tag="EJ-V-0001", profile_id=None)
    assert eq["equipment_id"] == "EQ-1"
    assert prof is not None and prof["profile_id"] == "STATIC_VESSEL"       # de los datos iniciales
    assert leer_metadatos(db, equipment_id="NO", tag=None, profile_id=None) == (None, None)

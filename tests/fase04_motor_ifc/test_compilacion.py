"""Compilación: determinismo (T50), artifact_id, filas que encajan en las tablas de Supabase, IFC e informes en
Storage, huella del motor y relleno de extracted_fields.

Viene de hack-tc03: ``test_silver_to_gold_bundle_and_t50_determinism``, ``test_migration_0401_sql_conventions_and_columns``
e ``test_incomplete_json_draft_faults_and_t50_determinism`` de ``tests/test_ifc_tables_inspector.py``,
``test_la_version_del_motor_cambia_con_el_codigo…`` de ``tests/test_ifc_queue_worker.py`` y el índice RAG
(``rag/indice.py``). Las columnas se comprueban contra ``supabase/migrations`` (el almacén local rechaza las que no
existen).
"""
import copy
import hashlib
from pathlib import Path

import pytest

from vellum.core.almacen import AlmacenLocal
from vellum.core.contrato import capas
from vellum.core.contrato import esquema as S
from vellum.fase04_motor_ifc import campos
from vellum.fase04_motor_ifc.compilacion import compilar, compilar_version, engine_version, guardar_compilacion

TS = "2026-11-25T00:00:00"


def test_t50_determinism_and_artifact_row(vessel, tmp_path):
    c1 = compilar(vessel, snapshot_id="SNAP-1", out_dir=tmp_path / "r1", timestamp=TS, equipment_id="EQ-9")
    c2 = compilar(vessel, snapshot_id="SNAP-1", out_dir=tmp_path / "r2", timestamp=TS, equipment_id="EQ-9")
    assert c1.ifc_artifact["sha256"] == c2.ifc_artifact["sha256"] == hashlib.sha256(
        Path(c1.ifc_path).read_bytes()).hexdigest()
    assert c1.artifact_id == c2.artifact_id
    art = c1.ifc_artifact
    assert (art["status"], art["schema_valid"], art["ids_valid"]) == ("DRAFT", None, None)   # sin validar aún
    assert art["uri"] == f"SNAP-1/{c1.artifact_id}/model.ifc" and art["created_at"] == f"{TS}+00:00"
    assert {r["equipment_id"] for r in [art, *c1.ifc_component_map]} == {"EQ-9"}
    assert len(c1.piping_ports) == len(vessel.nozzles)
    assert c1.assembly.component("SHELL") is not None          # lo que necesita G10


def test_artifact_id_changes_with_engine_schema_and_previous(vessel, tmp_path):
    ids = {compilar(vessel, snapshot_id="S", out_dir=tmp_path / str(i), timestamp=TS, **kw).artifact_id
           for i, kw in enumerate([{}, {"compiler_version": "otro"}, {"schema": "IFC4X3"},
                                   {"previous_content_hash": "abc"}])}
    assert len(ids) == 4


def test_incomplete_json_still_compiles_with_blocking_faults(tmp_path):
    minimal = S.EquipmentModel(
        tag=S.text("V-INC", confidence=0.95), rev="1",
        equipment_type=S.EquipmentTypeField(value=S.EquipmentType.VERTICAL_VESSEL, confidence=0.95),
        nozzles=[S.Nozzle(mark=S.Text(value="N1", confidence=0.25), service=S.Text(value="INLET", confidence=0.25))],
    )
    c1 = compilar(minimal, snapshot_id="SNAP-INC", out_dir=tmp_path / "r1", timestamp=TS)
    c2 = compilar(minimal, snapshot_id="SNAP-INC", out_dir=tmp_path / "r2", timestamp=TS)
    assert c1.ifc_artifact["sha256"] == c2.ifc_artifact["sha256"]
    assert c1.fault_report.blocking                             # MIN_NOZZLES y campos obligatorios


def test_rows_fit_supabase_tables_and_files_go_to_storage(vessel, tmp_path):
    db = AlmacenLocal(tmp_path / "almacen")
    comp = compilar(vessel, snapshot_id="SNAP-1", out_dir=tmp_path / "out", timestamp=TS, equipment_id="EQ-9")
    guardar_compilacion(db, comp)
    assert db.leer("ifc_artifacts") == [comp.ifc_artifact | {"created_at": comp.ifc_artifact["created_at"]}]
    assert len(db.leer("ifc_component_map")) == len(comp.ifc_component_map)
    carpeta = f"SNAP-1/{comp.artifact_id}"
    assert [k for k, _ in db.listar("ifc")] == [f"{carpeta}/model.ifc"]
    assert {k.rsplit("/", 1)[1] for k, _ in db.listar("reports")} == {
        "equipment.json", "faults.json", "ifc_component_map.json", "piping_ports.json"}
    # recompilar el mismo artefacto lo deja otra vez sin validar
    db.actualizar("ifc_artifacts", [{"artifact_id": comp.artifact_id, "status": "VALIDATED", "schema_valid": True}],
                  "artifact_id")
    guardar_compilacion(db, comp, informes=False)
    fila = db.leer("ifc_artifacts")[0]
    assert (fila["status"], fila["schema_valid"]) == ("DRAFT", None)


@pytest.fixture
def db_con_version(tmp_path, ejemplo):
    db = AlmacenLocal(tmp_path / "almacen")
    modelo = ejemplo("EJ-V-0001_rev1.modelo")
    db.guardar("equipment", [{"equipment_id": "EQ-1", "tag": "EJ-V-0001", "profile_id": "STATIC_VESSEL"}],
               "equipment_id")
    db.guardar("extractions", [{"extraction_id": "ex-1", "equipment_id": "EQ-1", "tag": "EJ-V-0001", "rev": 1,
                                "payload": ejemplo("EJ-V-0001_rev1.lecturas")}], "extraction_id")
    db.guardar("validated_extractions", [{
        "validated_extraction_id": "vx-1", "extraction_id": "ex-1", "equipment_id": "EQ-1", "tag": "EJ-V-0001",
        "rev": 1, "profile_id": "STATIC_VESSEL", "payload": modelo, "json_sha256": capas.model_sha256(modelo),
        "status": "VALIDATED", "created_at": "2026-11-26T00:00:00+00:00"}], "validated_extraction_id")
    return db, modelo


def test_compilar_version_from_store(db_con_version, tmp_path):
    db, _ = db_con_version
    vistos = []
    comp = compilar_version(db, "VALIDATED", "vx-1", out_dir=tmp_path / "out", timestamp=TS,
                            validar=lambda m: vistos.append(("validar", m.tag_value)),
                            comprobar=lambda m: vistos.append(("comprobar", m.tag_value)) or [])
    assert vistos == [("validar", "EJ-V-0001"), ("comprobar", "EJ-V-0001")]
    art = db.leer("ifc_artifacts")[0]
    assert (art["snapshot_id"], art["extraction_id"], art["equipment_id"]) == ("vx-1", "vx-1", "EQ-1")
    assert art["compiler_version"] == engine_version()
    assert comp.ifc_template == "vessel"


def test_extracted_fields_for_versions_without_row(db_con_version):
    db, modelo = db_con_version
    mod = copy.deepcopy(modelo)
    mod["attributes"]["design"]["design_pressure"]["v"] = 12.5
    db.guardar("modified_extractions", [{
        "modification_id": "mx-1", "validated_extraction_id": "vx-1", "tag": "EJ-V-0001", "rev": 1, "payload": mod,
        "json_sha256": capas.model_sha256(mod), "modified_at": "2026-11-27T00:00:00+00:00"}], "modification_id")
    # la fase 03 ya escribió la suya: no se toca
    db.guardar("extracted_fields", [{"json_id": "vx-1", "source_table": "VALIDATED",
                                     "validated_extraction_id": "vx-1", "n_fields": 0, "fields": []}], "json_id")
    assert [p["json_id"] for p in campos.pendientes(db)] == ["mx-1"]
    res = campos.rellenar(db, log=lambda _l: None)
    assert (res["pendientes"], res["desglosadas"], res["errores"]) == (1, 1, [])
    filas = {f["json_id"]: f for f in db.leer("extracted_fields")}
    assert filas["vx-1"]["n_fields"] == 0
    m = filas["mx-1"]
    assert (m["source_table"], m["modification_id"], m["equipment_id"]) == ("MODIFIED", "mx-1", "EQ-1")
    assert m["json_sha256"] == capas.model_sha256(mod) and m["n_fields"] == len(m["fields"]) > 0
    assert campos.rellenar(db, log=lambda _l: None)["pendientes"] == 0      # idempotente


def test_extracted_fields_skips_rejected_originals(db_con_version):
    db, _ = db_con_version
    db.actualizar("validated_extractions", [{"validated_extraction_id": "vx-1", "status": "REJECTED"}],
                  "validated_extraction_id")
    assert campos.pendientes(db) == []


def test_engine_version_changes_with_code_not_line_endings(tmp_path):
    root = tmp_path / "vellum"
    (root / "fase04_motor_ifc").mkdir(parents=True)
    (root / "core" / "normas").mkdir(parents=True)
    f = root / "fase04_motor_ifc" / "motor.py"
    f.write_bytes(b"x = 1\n")
    v1 = engine_version(root)
    f.write_bytes(b"x = 1\r\n")
    assert engine_version(root) == v1
    f.write_bytes(b"x = 2\n")
    v2 = engine_version(root)
    assert v2 != v1
    (root / "core" / "normas" / "tabla.yaml").write_text("a: 1\n")
    assert engine_version(root) != v2
    assert engine_version(root, label="recompilar").endswith("+recompilar")

"""Los cuatro controles sobre la compilación de la fase 04 y el estado del artefacto, y su guardado en el almacén.

Viene de hack-tc03: los casos de ``compile_and_inspect_bundle`` de ``tests/test_ifc_tables_inspector.py`` (columnas,
T50, JSON incompleto en DRAFT, plantilla genérica, ejemplos del contrato) y ``tests/test_ifc_pesos_no_bloquean.py``.
Los resultados de G08–G11 ya no van a ``ops.execution_gates``: van a ``ifc_artifacts``, ``ifc_inspections`` y
``reference_comparisons``.
"""
import copy
import json
from types import SimpleNamespace

import pytest

from vellum.core.almacen import AlmacenLocal
from vellum.core.contrato import capas
from vellum.core.contrato import esquema as S
from vellum.fase04_motor_ifc.compilacion import compilar, guardar_compilacion
from vellum.fase04_motor_ifc.entrada import enrich_equipment_from_bronze
from vellum.fase05_validacion_ifc.controles import NO_BLOQUEAN_IFC, guardar_validacion, validar

TS = "2026-11-25T00:00:00"


def cadena(model, tmp_path, *, reference_ifc=None, validacion=None, **kw):
    """Compila (fase 04) y valida (fase 05) como hacía ``compile_and_inspect_bundle``."""
    comp = compilar(model, snapshot_id=kw.pop("snapshot_id", "SNAP"), out_dir=tmp_path / "out", timestamp=TS,
                    validacion=validacion, **kw)
    v = validar(comp.ifc_path, comp.model, comp.assembly, artifact_id=comp.artifact_id,
                fault_report=comp.fault_report, reference_ifc=reference_ifc, timestamp=comp.created_at,
                equipment_id=comp.ifc_artifact["equipment_id"])
    return comp, v


def test_samples_pass_all_controls(any_sample, tmp_path):
    comp, v = cadena(any_sample, tmp_path)
    assert v.validation_passed and v.inspection_passed
    assert [(c.codigo, c.resultado) for c in v.controles] == [
        ("G08", "PASS"), ("G09", "PASS"), ("G10", "PASS"), ("G11", "SKIPPED_REFERENCE_UNAVAILABLE")]
    assert v.status == "VALIDATED" and v.schema_valid and v.ids_valid


def test_rows_have_the_table_columns_and_equipment(vessel, tmp_path):
    comp, v = cadena(vessel, tmp_path, equipment_id="EQ-9")
    assert set(v.ifc_inspections[0]) == {
        "artifact_id", "component_id", "check_code", "expected_value", "measured_value", "unit", "error_abs",
        "tolerance", "result", "method", "inspected_at", "equipment_id"}
    assert set(v.reference_comparison) == {
        "artifact_id", "reference_uri", "status", "metrics", "notes", "compared_at", "equipment_id"}
    assert {r["equipment_id"] for r in [v.reference_comparison, *v.ifc_inspections]} == {"EQ-9"}
    assert v.ifc_inspections[0]["inspected_at"] == comp.created_at


def test_incomplete_json_is_draft_but_visible(tmp_path):
    minimal = S.EquipmentModel(
        tag=S.text("V-INC", confidence=0.95), rev="1",
        equipment_type=S.EquipmentTypeField(value=S.EquipmentType.VERTICAL_VESSEL, confidence=0.95),
        nozzles=[S.Nozzle(mark=S.Text(value="N1", confidence=0.25), service=S.Text(value="INLET", confidence=0.25))],
    )
    comp, v = cadena(minimal, tmp_path)
    assert v.validation_passed and v.inspection_passed
    assert v.status == "DRAFT"           # el fault bloqueante MIN_NOZZLES / campos obligatorios impide VALIDATED
    assert v.fault_report.blocking


def test_geometry_mismatch_rejects(vessel, tmp_path):
    comp = compilar(vessel, snapshot_id="S", out_dir=tmp_path, timestamp=TS)
    otro = vessel.model_copy(deep=True)
    otro.nozzle("N1").elevation = S.length(7000)         # el IFC dice 6500
    from vellum.fase04_motor_ifc.geometria import build_assembly
    v = validar(comp.ifc_path, otro, build_assembly(otro), artifact_id=comp.artifact_id, timestamp=TS)
    assert v.control("G10").resultado == "FAIL" and v.status == "REJECTED"
    assert any(f.rule == "A09:IFC_INSPECTOR" for f in v.fault_report.blocking)


def test_weight_warnings_stay_in_the_report_but_do_not_hold_the_ifc(ejemplo, tmp_path):
    """Un aviso de pesos (validador de la fase 03) sigue como falta bloqueante, pero el IFC queda igual."""
    base = ejemplo("EJ-V-0001_rev1.modelo")
    _, v_base = cadena(copy.deepcopy(base), tmp_path / "base")
    hallazgo = SimpleNamespace(severity="error", fields=["weights.empty"], message="vacío por encima de operación",
                               code="WEIGHT_ORDER", values={})
    _, v = cadena(copy.deepcopy(base), tmp_path / "pesos", validacion=SimpleNamespace(findings=[hallazgo]))
    pesos = [f for f in v.fault_report.blocking if f.rule in NO_BLOQUEAN_IFC]
    assert pesos, "el aviso de pesos tiene que seguir en el informe de faltas"
    assert v.status == v_base.status == "VALIDATED"
    otro = SimpleNamespace(severity="error", fields=["shell.thickness"], message="espesor", code="SHELL_T", values={})
    _, v2 = cadena(copy.deepcopy(base), tmp_path / "otro", validacion=SimpleNamespace(findings=[otro]))
    assert v2.status == "DRAFT"         # otro error de validador sí retiene el IFC


def test_generic_box_template(tmp_path):
    raw = S.EquipmentModel(
        tag=S.text("X-900", confidence=0.95), rev="1",
        equipment_type=S.EquipmentTypeField(value=S.EquipmentType.OTHER, confidence=0.8),
        nozzles=[S.Nozzle(mark=S.text("N1"), size=S.nps(4), rating=S.integer(150), orientation=S.angle(90),
                          elevation=S.length(1000))],
    )
    enriched, tpl = enrich_equipment_from_bronze(raw, equipment_meta={"support_type": "SKIRT"},
                                                 profile_meta={"ifc_template": "generic_box"})
    comp, v = cadena(enriched, tmp_path, ifc_template=tpl)
    assert v.validation_passed and v.inspection_passed
    assert {"ENVELOPE_LENGTH", "ENVELOPE_WIDTH", "ENVELOPE_HEIGHT"} <= {r["check_code"] for r in v.ifc_inspections}


@pytest.mark.parametrize("name", ["EJ-V-0001_rev1", "EJ-K-0001_rev0"])
@pytest.mark.parametrize("schema", ["IFC4", "IFC4X3"])
def test_contract_examples_compile_validate_and_inspect(ejemplo, tmp_path, name, schema):
    payload = ejemplo(f"{name}.modelo")
    comp, v = cadena(payload, tmp_path, schema=schema, snapshot_id=f"CAPAB-{payload['equipment']['tag']}")
    assert v.validation_passed, f"{name} falló validación (G08/G09)"
    fails = [(r["component_id"], r["check_code"]) for r in v.ifc_inspections if r["result"] != "PASS"]
    assert v.inspection_passed, f"{name} falló G10: {fails}"


def test_saved_to_the_store(vessel, tmp_path):
    db = AlmacenLocal(tmp_path / "almacen")
    comp, v = cadena(vessel, tmp_path, equipment_id="EQ-9")
    with pytest.raises(ValueError, match="guarda antes la compilación"):
        guardar_validacion(db, v)
    guardar_compilacion(db, comp)
    guardar_validacion(db, v)
    art = db.leer("ifc_artifacts")[0]
    assert (art["status"], art["schema_valid"], art["ids_valid"]) == ("VALIDATED", True, True)
    assert len(db.leer("ifc_inspections")) == len(v.ifc_inspections)
    assert db.leer("reference_comparisons")[0]["status"] == "SKIPPED_REFERENCE_UNAVAILABLE"
    informes = {k.rsplit("/", 1)[1]: k for k, _ in db.listar("reports")}
    resumen = json.loads(db.bajar("reports", informes["validacion.json"]).read_text())
    assert [c["codigo"] for c in resumen["controles"]] == ["G08", "G09", "G10", "G11"]
    # validar otra vez sustituye las mediciones, no las duplica
    guardar_validacion(db, v, informes=False)
    assert len(db.leer("ifc_inspections")) == len(v.ifc_inspections)


def test_reference_uri_is_the_storage_key(vessel, tmp_path):
    comp = compilar(vessel, snapshot_id="S", out_dir=tmp_path, timestamp=TS)
    v = validar(comp.ifc_path, comp.model, comp.assembly, artifact_id=comp.artifact_id,
                reference_ifc=comp.ifc_path, reference_uri="EQ-1/ref.ifc", timestamp=TS)
    assert v.reference_comparison["reference_uri"] == "EQ-1/ref.ifc"
    assert v.control("G11").resultado == "PASS"


def test_contract_hash_is_untouched_by_compiling(ejemplo, tmp_path):
    payload = ejemplo("EJ-V-0001_rev1.modelo")
    antes = capas.model_sha256(payload)
    cadena(payload, tmp_path)
    assert capas.model_sha256(payload) == antes

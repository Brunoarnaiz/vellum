"""G08 (esquema y comprobaciones propias) y G09 (IDS) sobre los IFC del motor.

Viene de hack-tc03: ``tests/test_ifc.py`` (``test_ifc_valid``, ``test_tessellated_valid``), los casos de validación de
``tests/test_ifc_tables_inspector.py`` y ``test_compat_genera_ifc_valido`` de ``tests/test_contract_layers.py``.
"""
import pytest

from vellum.core.contrato import esquema as S
from vellum.core.contrato import muestras as samples
from vellum.core.contrato.capas.compat import to_equipment_model
from vellum.fase04_motor_ifc.faults import detect_faults
from vellum.fase04_motor_ifc.geometria import build_assembly
from vellum.fase04_motor_ifc.ifc import write_ifc
from vellum.fase05_validacion_ifc.g08_esquema import validate_ifc
from vellum.fase05_validacion_ifc.g09_ids import IDS_PATH, build_ids, run_ids

TS = "2026-11-25T00:00:00"


@pytest.mark.parametrize("schema", ["IFC4", "IFC4X3"])
def test_ifc_valid(any_sample, schema, tmp_path):
    f = write_ifc(any_sample, tmp_path / "x.ifc", schema=schema, timestamp=TS)
    rep = validate_ifc(f, ids_html=tmp_path / "ids.html")
    assert rep.schema_errors == []
    failed = [c.name for c in rep.checks if not c.passed]
    assert rep.ok and not failed, failed
    assert rep.ids["status"]
    assert (tmp_path / "ids.html").exists()


def test_tessellated_valid(vessel):
    assert validate_ifc(write_ifc(vessel, geometry="tessellated", timestamp=TS), ids=False).ok


def test_ids_file_ships_with_the_package_and_matches_the_code():
    assert IDS_PATH.exists() and IDS_PATH.parent.name == "g09_ids"
    nombres = {s.name for s in build_ids().specifications}
    assert {"Equipo con TAG y nombre", "Puerto de proceso por boquilla"} <= nombres
    assert all(n in IDS_PATH.read_text(encoding="utf-8") for n in nombres)


def test_ids_catches_a_missing_pset(vessel):
    f = write_ifc(vessel, timestamp=TS)
    for rel in list(f.by_type("IfcRelDefinesByProperties")):
        if rel.RelatingPropertyDefinition.Name == "GA2M_Nozzle":
            f.remove(rel)
    res = run_ids(f)
    assert not res["status"] and "Boquilla con marca, tamaño, clase y trazabilidad" in res["failed"]


def test_schema_and_own_checks_catch_a_broken_file(vessel):
    f = write_ifc(vessel, timestamp=TS)
    port = f.by_type("IfcDistributionPort")[0]
    for rel in f.by_type("IfcRelNests"):
        rel.RelatedObjects = [p for p in rel.RelatedObjects if p != port]
    rep = validate_ifc(f, ids=False)
    assert not rep.ok
    assert any(c.name == "Un IfcDistributionPort por boquilla" and not c.passed for c in rep.checks)


def test_degenerate_inputs_still_give_a_valid_ifc(tmp_path):
    m = samples.vertical_vessel("V-HARD")
    dup = m.nozzles[0].model_copy(deep=True)
    dup.orientation = S.angle(270)
    m.nozzles.append(dup)
    m.nozzles[0].direction = S.NozzleDirectionField(value=S.NozzleDirection.CUSTOM)
    m.nozzles[0].direction_vector = [0.0, 0.0, 0.0]
    m.nozzles[0].projection = S.length(100)
    m.support.skirt.height = S.length(20)
    m.support.skirt.base_ring_thickness = S.length(30)
    f = write_ifc(m, tmp_path / "hardened.ifc", timestamp=TS, assembly=build_assembly(m))
    rep = validate_ifc(f, ids=True)
    assert rep.ok, rep.to_markdown()


def test_faults_in_the_ifc_keep_it_valid(tmp_path):
    m = samples.vertical_vessel("V-201")
    m.nozzles[0].elevation.confidence = 0.2
    f = write_ifc(m, tmp_path / "v201.ifc", timestamp=TS, fault_report=detect_faults(m))
    assert validate_ifc(f, ids=True).ok


def test_compat_genera_ifc_valido(ejemplo):
    m = to_equipment_model(ejemplo("EJ-V-0001_rev1.modelo"), ejemplo("EJ-V-0001_rev1.lecturas"))
    assert validate_ifc(write_ifc(m, None, timestamp="2026-11-26T00:00:00"), ids=False).ok

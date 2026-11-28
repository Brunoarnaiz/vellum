"""G10 · Inspector geométrico de ida y vuelta: pasa en todas las familias y caza IFC corrompidos aunque los psets
sigan diciendo lo correcto.

Viene de hack-tc03: los casos del inspector de ``tests/test_ifc_tables_inspector.py`` (T29, T30, máquinas y soportes,
altura total, fondos, elevación, azimut y choques). El ``Assembly`` lo construye la fase 04 y se pasa al inspector.
"""
import pytest

from vellum.core.contrato import esquema as S
from vellum.core.contrato import muestras as samples
from vellum.core.contrato.faults import FaultKind, FaultSeverity
from vellum.fase04_motor_ifc.geometria import build_assembly
from vellum.fase04_motor_ifc.ifc import write_ifc
from vellum.fase05_validacion_ifc.g10_geometria import inspect_ifc
from vellum.fase05_validacion_ifc.lectura import open_ifc

TS = "2026-11-25T00:00:00"


def inspeccionar(p, m, **kw):
    return inspect_ifc(p, m, assembly=build_assembly(m, **kw))


def test_the_assembly_is_required(vessel, tmp_path):
    p = tmp_path / "v.ifc"
    write_ifc(vessel, p, timestamp=TS)
    with pytest.raises(ValueError, match="Assembly"):
        inspect_ifc(p, vessel, assembly=None)


def test_inspector_passes_all_samples(any_sample, tmp_path):
    p = tmp_path / f"{any_sample.tag_value}.ifc"
    write_ifc(any_sample, p, timestamp=TS)
    rep = inspeccionar(p, any_sample)
    assert rep.passed, rep.to_markdown()
    rows = rep.to_gold_rows("art-sample", inspected_at="2026-11-25T00:00:00+00:00")
    assert rows and all(r["result"] == "PASS" for r in rows)


def test_inspector_t29_catches_shell_diameter_lie(vessel, tmp_path):
    """T29: los psets dicen el OD nominal, pero la geometría real del IFC mide el doble."""
    p = tmp_path / "corrupt_t29.ifc"
    f = write_ifc(vessel, p, timestamp=TS)
    shell = next(e for e in f.by_type("IfcBuildingElementPart") if e.Tag == "SHELL")
    solid = shell.Representation.Representations[0].Items[0]
    solid.SweptArea.Radius = solid.SweptArea.Radius * 2.0  # psets intactos
    f.write(str(p))
    rep = inspeccionar(p, vessel)
    assert not rep.passed
    shell_chk = next(c for c in rep.checks if c.component_id == "SHELL" and c.check_code == "SHELL_OD")
    assert shell_chk.result == "FAIL" and shell_chk.error_abs > 1000.0
    assert any(flt.kind == FaultKind.INCORRECT and flt.severity == FaultSeverity.BLOCKING for flt in rep.faults)


def test_inspector_t30_catches_nozzle_placement_and_unit_error(vessel, tmp_path):
    """T30: error de colocación en una boquilla y error de unidad en el IFC."""
    p1 = tmp_path / "corrupt_place.ifc"
    f1 = write_ifc(vessel, p1, timestamp=TS)
    n1 = next(e for e in f1.by_type("IfcPipeFitting") if e.Tag == "NOZZLE:N1")
    loc = n1.ObjectPlacement.RelativePlacement.Location
    x, y, z = loc.Coordinates
    loc.Coordinates = (x + 250.0, y, z)
    f1.write(str(p1))
    rep1 = inspeccionar(p1, vessel)
    assert not rep1.passed
    n1_chk = next(c for c in rep1.checks if c.component_id == "NOZZLE:N1" and c.check_code == "NOZZLE_XYZ_ERR")
    assert n1_chk.result == "FAIL" and n1_chk.measured_value == pytest.approx(250.0, abs=1.0)

    p2 = tmp_path / "corrupt_unit.ifc"
    f2 = write_ifc(vessel, p2, timestamp=TS)
    for u in f2.by_type("IfcSIUnit"):
        if u.UnitType == "LENGTHUNIT":
            u.Prefix = None  # metros en lugar de mm
    f2.write(str(p2))
    rep2 = inspeccionar(p2, vessel)
    assert not rep2.passed
    assert next(c for c in rep2.checks if c.check_code == "UNIT_SCALE").result == "FAIL"


def test_inspector_checks_machines_and_supports(tmp_path):
    for m, codigos in ((samples.pump(), {("BASEPLATE", "BASEPLATE_LENGTH"), ("BASEPLATE", "BASEPLATE_WIDTH"),
                                         ("CASING", "CASING_OD")}),
                       (samples.horizontal_drum(), {"SADDLE_WIDTH"}),
                       (samples.vertical_on_legs(), {"LEG_HEIGHT"})):
        p = tmp_path / f"{m.tag_value}.ifc"
        write_ifc(m, p, timestamp=TS)
        rep = inspeccionar(p, m)
        assert rep.passed, rep.to_markdown()
        hechos = {(c.component_id, c.check_code) for c in rep.checks} | {c.check_code for c in rep.checks}
        assert codigos <= hechos


def test_inspector_overall_head_elev_azimuth_and_collisions(vessel, tmp_path):
    p = tmp_path / "vessel_ok.ifc"
    write_ifc(vessel, p, timestamp=TS)
    rep = inspeccionar(p, vessel)
    assert rep.passed, rep.to_markdown()
    codes = {(c.component_id, c.check_code): c for c in rep.checks}
    for clave in (("ROOT", "OVERALL_HEIGHT"), ("HEAD:TOP", "HEAD_DEPTH"), ("HEAD:BOTTOM", "HEAD_DEPTH"),
                  ("NOZZLE:N1", "NOZZLE_ELEV_ERR"), ("NOZZLE:N1", "NOZZLE_AZIMUTH_ERR"),
                  ("NOZZLE:N1", "FLANGE_OUTSIDE_SHELL")):
        assert clave in codes
    assert codes[("NOZZLES", "NOZZLE_COLLISION")].measured_value == 0.0

    # N3 encima de N1 (choque) y TI1 metida en la envolvente
    p_bad = tmp_path / "vessel_clash.ifc"
    f_bad = open_ifc(p)
    fit = {e.Tag: e for e in f_bad.by_type("IfcPipeFitting")}
    n1_pos = fit["NOZZLE:N1"].ObjectPlacement.RelativePlacement.Location.Coordinates
    fit["NOZZLE:N3"].ObjectPlacement.RelativePlacement.Location.Coordinates = tuple(float(c) for c in n1_pos)
    ti1_loc = fit["NOZZLE:TI1"].ObjectPlacement.RelativePlacement.Location
    ti1_loc.Coordinates = (100.0, 0.0, float(ti1_loc.Coordinates[2]))
    f_bad.write(str(p_bad))
    rep_bad = inspeccionar(p_bad, vessel)
    assert not rep_bad.passed
    bad = {(c.component_id, c.check_code): c for c in rep_bad.checks}
    assert bad[("NOZZLES", "NOZZLE_COLLISION")].result == "FAIL"
    assert bad[("NOZZLE:TI1", "FLANGE_OUTSIDE_SHELL")].result == "FAIL"


def test_bottom_head_elbow_nozzle_inspects(tmp_path):
    m = samples.vertical_vessel("BF-C-TEST")
    m.conventions.elevation_datum = S.ElevationDatumField(value=S.ElevationDatum.BTL)
    m.nozzles.append(S.Nozzle(
        mark=S.text("B2"), size=S.nps(26), rating=S.integer(300), flange_type=S.text("WN RF Serie B"),
        schedule=S.text("26"), service=S.text("BOTTOM OUTLET"),
        location=S.NozzleLocationField(value=S.NozzleLocation.BOTTOM_HEAD),
        direction=S.NozzleDirectionField(value=S.NozzleDirection.RADIAL),
        elevation=S.length(-1800), orientation=S.angle(180), projection=S.length(2500),
    ))
    p = tmp_path / "b2.ifc"
    write_ifc(m, p, timestamp=TS)
    assert inspeccionar(p, m).passed

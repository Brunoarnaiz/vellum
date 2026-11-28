"""Viene de hack-tc03: ``tests/test_diff_synth_validators.py`` (la parte del diff; el banco sintético no está migrado y los validadores son de la fase 03)."""
import pytest

from vellum.core.contrato import muestras as samples
from vellum.core.contrato import esquema as S
from vellum.fase06_revision.delta import diff, diff_ifc
from vellum.fase04_motor_ifc.ifc import write_ifc


# ---------------------------------------------------------------- diff
def test_idempotence(any_sample):
    d = diff(any_sample, any_sample)
    assert d.is_empty() and not d.administrative


def test_skirt_groups_elevations(vessel):
    b = samples.vertical_vessel()
    b.rev = "B"
    b.support.skirt.height = S.length(2150)
    for n in b.nozzles:
        if n.elevation.value is not None:
            n.elevation = S.length(n.elevation.value + 150)
    d = diff(vessel, b)
    assert len(d.changes) == 1
    root = d.changes[0]
    assert root.change_type == "skirt_height" and root.delta == pytest.approx(150)
    assert {c.element for c in root.derived} >= {"NOZZLE:N1", "NOZZLE:N3", "NOZZLE:M1"}


def test_skirt_with_btl_datum_moves_nothing():
    a = samples.vertical_vessel()
    a.conventions.elevation_datum = S.ElevationDatumField(value=S.ElevationDatum.BTL)
    b = a.model_copy(deep=True)
    b.support.skirt.height = S.length(2300)
    d = diff(a, b)
    assert len(d.all_changes()) == 1


def test_nozzle_moved_plus_skirt_intrinsic(vessel):
    b = samples.vertical_vessel()
    b.support.skirt.height = S.length(2150)
    for n in b.nozzles:
        if n.elevation.value is not None:
            n.elevation = S.length(n.elevation.value + 150)
    b.nozzle("N3").elevation = S.length(4200 + 150 - 200)
    rec = {(r["element"], r["field"]): r for r in diff(vessel, b).records()}
    assert rec[("NOZZLE:N3", "elevation")]["delta"] == pytest.approx(-200)
    assert rec[("NOZZLE:N3", "elevation")]["primary"]


def test_rename_not_add_remove(vessel):
    b = samples.vertical_vessel()
    b.nozzle("TI1").mark = S.text("TI1A")
    d = diff(vessel, b)
    kinds = [c.kind for c in d.all_changes()]
    assert kinds == ["renamed"]


def test_below_tolerance_not_reported(vessel):
    b = samples.vertical_vessel()
    b.nozzle("N1").elevation = S.length(6500.6)
    b.nozzle("N3").orientation = S.angle(180.3)
    assert diff(vessel, b).is_empty()


def test_unit_change_is_not_a_change(vessel):
    b = samples.vertical_vessel()
    b.nozzle("N1").elevation = S.length(6.5, "m")
    b.shell.inside_diameter = S.length(200, "cm")
    assert diff(vessel, b).is_empty()


def test_low_confidence_is_pending(vessel):
    b = samples.vertical_vessel()
    b.design.design_pressure = S.pressure(12, confidence=0.3)
    d = diff(vessel, b)
    assert not d.changes and len(d.pending) == 1


def test_admin_separate(vessel):
    b = samples.vertical_vessel()
    b.revision.letter = S.text("B")
    b.revision.notes = [S.text("NOTA NUEVA")]
    d = diff(vessel, b)
    assert d.is_empty() and len(d.administrative) == 2


def test_messages_spanish(vessel):
    b = samples.vertical_vessel()
    b.nozzle("N3").elevation = S.length(4400)
    b.weights.operating = S.mass(25800)
    msgs = [c.message for c in diff(vessel, b).all_changes()]
    assert any("N3 se desplaza +200 mm en elevación" in m for m in msgs)
    assert any("peso en operación +800 kg" in m for m in msgs)


def test_ifc_diff_by_guid(vessel):
    b = samples.vertical_vessel()
    b.nozzle("N3").elevation = S.length(4400)
    b.nozzles.append(samples._nz("N9", 2, 300, "NUEVA", elev=5000, orient=200, proj=1200))
    out = diff_ifc(write_ifc(vessel, timestamp="x"), write_ifc(b, timestamp="x"))
    assert any("N9" in n for n in out["added"])
    moved = {m["name"]: m["delta_mm"] for m in out["moved"]}
    assert moved["V-101 Boquilla N3"][2] == pytest.approx(200)

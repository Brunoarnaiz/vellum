"""Geometría paramétrica: familias, boquillas, convenciones, origen y supuestos.

Viene de hack-tc03: ``tests/test_standards_geometry.py`` (la parte de geometría; las tablas de normas están en
``tests/core``) y los casos de geometría de ``tests/test_ifc_tables_inspector.py``.
"""
import numpy as np
import pytest

from vellum.core.contrato import esquema as S
from vellum.core.contrato import fisica as PH
from vellum.core.contrato import muestras as samples
from vellum.fase04_motor_ifc.geometria import build_assembly


def test_assembly_all_samples(any_sample):
    asm = build_assembly(any_sample)
    assert asm.components
    assert len(asm.ports) == len(any_sample.nozzles)
    for c in asm.components:
        assert len(c.mesh().faces) > 0, c.key
    keys = [c.key for c in asm.components]
    assert len(keys) == len(set(keys))


def test_vertical_vessel_nozzle_positions(vessel):
    asm = build_assembly(vessel)  # origen = datum del plano (cara inferior del anillo base)
    p = {pt.mark: pt for pt in asm.ports}
    # N1: elevación 6500, orientación 90° (este), proyección 1300 desde el eje
    assert np.allclose(p["N1"].position, [1300, 0, 6500], atol=1e-6)
    assert np.allclose(p["N1"].direction, [1, 0, 0])
    # N3 a 180° (sur)
    assert np.allclose(p["N3"].position, [0, -1250, 4200], atol=1e-6)
    # N4 en el fondo superior: TL superior (2000 + 6000) + 800
    assert p["N4"].position[2] == pytest.approx(8800)
    # N2 en el fondo inferior: TL inferior (2000) - 800
    assert p["N2"].position[2] == pytest.approx(1200)
    assert asm.mesh().bounds[0][2] == pytest.approx(0, abs=1e-6)


def test_counterclockwise_convention(vessel):
    vessel.conventions.orientation_clockwise = S.Flag(value=False)
    p = {pt.mark: pt for pt in build_assembly(vessel).ports}
    assert np.allclose(p["N1"].direction, [-1, 0, 0])


def test_origin_options(vessel):
    p = {pt.mark: pt for pt in build_assembly(vessel, origin="btl").ports}
    assert p["N1"].position[2] == pytest.approx(4500)
    assert build_assembly(vessel, origin="base").mesh().bounds[0][2] == pytest.approx(0, abs=1e-6)


def test_assumptions_recorded():
    m = samples.vertical_vessel()
    m.nozzles[0].projection = S.Length()
    m.support.skirt.height = S.Length()
    paths = {a.path for a in build_assembly(m).assumptions}
    assert "nozzles[N1].projection" in paths and "support.skirt.height" in paths


def test_flange_face_is_nozzle_extreme(vessel):
    asm = build_assembly(vessel)
    for c in asm.components:
        if c.port is None:
            continue
        ext = float(np.max(c.mesh().vertices @ c.port.direction))
        assert ext == pytest.approx(float(c.port.position @ c.port.direction), abs=1e-6)


def test_straight_flange_inside_tangent_length(vessel):
    """La pestaña recta no alarga el equipo: está dentro de la TL-TL (BF-C-0003: virola desde z = 80)."""
    before_mesh = build_assembly(vessel).mesh().bounds
    before_cap = PH.capacity_m3(vessel)
    vessel.top_head.straight_flange = S.length(55)
    vessel.bottom_head.straight_flange = S.length(80)
    after = build_assembly(vessel).mesh().bounds
    assert np.allclose(before_mesh, after)
    assert PH.capacity_m3(vessel) == pytest.approx(before_cap)


def test_bottom_head_elbow_nozzle():
    """Boquilla de fondo inferior con salida radial bajo el fondo: bajante + cuello + cubo + brida B16.47 serie B."""
    m = samples.vertical_vessel("BF-C-TEST")
    m.conventions.elevation_datum = S.ElevationDatumField(value=S.ElevationDatum.BTL)
    m.nozzles.append(S.Nozzle(
        mark=S.text("B2"), size=S.nps(26), rating=S.integer(300), flange_type=S.text("WN RF Serie B"),
        schedule=S.text("26"), service=S.text("BOTTOM OUTLET"),
        location=S.NozzleLocationField(value=S.NozzleLocation.BOTTOM_HEAD),
        direction=S.NozzleDirectionField(value=S.NozzleDirection.RADIAL),
        elevation=S.length(-1800), orientation=S.angle(180), projection=S.length(2500),
    ))
    b2 = build_assembly(m).component("NOZZLE:B2")
    assert b2 is not None and len(b2.solids) == 4  # bajante vertical + cuello + cubo + brida
    assert b2.props["FlangeOD_mm"] == pytest.approx(34.12 * 25.4, abs=0.2)
    assert not b2.props["FlangeDimsEstimated"]


def test_nonstandard_nps_is_not_shrunk():
    """Boquilla no estándar DN1400 / 54": no debe encoger a 2" (60 mm)."""
    m = samples.vertical_vessel("V-BIG")
    m.nozzles.append(S.Nozzle(
        mark=S.text("MW1"), size=S.Quantity(value=54, unit="in"), rating=S.integer(150),
        location=S.NozzleLocationField(value=S.NozzleLocation.SHELL), elevation=S.length(3500),
        orientation=S.angle(0), projection=S.length(1400),
    ))
    mw = build_assembly(m).component("NOZZLE:MW1")
    assert mw is not None
    assert mw.props["NeckOD_mm"] > 1200.0
    assert mw.props["FlangeOD_mm"] > 1400.0


def test_geometry_hardening_degenerate_inputs():
    m = samples.vertical_vessel("V-HARD")
    # Marcas duplicadas, vector nulo, proyección menor que R y faldón <= anillo base
    dup = m.nozzles[0].model_copy(deep=True)
    dup.orientation = S.angle(270)
    m.nozzles.append(dup)
    m.nozzles[0].direction = S.NozzleDirectionField(value=S.NozzleDirection.CUSTOM)
    m.nozzles[0].direction_vector = [0.0, 0.0, 0.0]
    m.nozzles[0].projection = S.length(100)  # menor que R (~1016 mm)
    m.support.skirt.height = S.length(20)
    m.support.skirt.base_ring_thickness = S.length(30)
    asm = build_assembly(m)
    assert any("duplicada" in w.lower() for w in asm.warnings)
    assert len({c.key for c in asm.components}) == len(asm.components)

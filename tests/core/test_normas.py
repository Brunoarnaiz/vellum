"""Tablas de normas (tubería, bridas, materiales) y perfiles de fondos.

Los tests del ensamblaje 3D de hack-tc03 (tests/test_standards_geometry.py) van con el motor IFC (fase 04).
"""
import math

import pytest

from vellum.core.normas.fondos import head_profile, outer_profile
from vellum.core.contrato.esquema import HeadType
from vellum.core.normas import bridas as FL
from vellum.core.normas import materiales as MAT
from vellum.core.normas import tuberia as P


def test_pipe_tables():
    assert P.pipe_od(6) == 168.3
    assert P.nps_to_dn(8) == 200 and P.dn_to_nps(150) == 6
    assert P.wall_thickness(4, "SCH 80") == 8.56
    assert P.wall_thickness(4, "40S") == 6.02
    assert P.step_nps(6, 1) == 8 and P.step_nps(6, -1) == 4


def test_flange_tables():
    f = FL.flange(6, 150)
    assert f.od == pytest.approx(279.4) and f.bolt_count == 8
    assert FL.flange(6, 300).od > f.od
    assert FL.flange(30, 150).estimated
    with pytest.raises(KeyError):
        FL.flange(6, 125)


def test_flange_pt_rating():
    assert FL.flange_rating(150, 38) == pytest.approx(19.6)
    assert FL.flange_rating(300, 200) == pytest.approx(43.8)
    assert 13.8 > FL.flange_rating(150, 225) > 12.1
    assert FL.min_class_for(25, 100) == 300
    assert FL.flange_rating(150, 100, "SA-240 316L") < FL.flange_rating(150, 100, "SA-516-70")


def test_materials():
    assert MAT.normalize_material("SA-516 Gr.70") == "SA-516-70"
    assert MAT.normalize_material("A 516-70") == "SA-516-70"
    assert MAT.allowable_stress("SA-516-70", 200) == 138


@pytest.mark.parametrize("ht,ratio", [
    (HeadType.ELLIPSOIDAL_2_1, 0.25), (HeadType.HEMISPHERICAL, 0.5), (HeadType.TORISPHERICAL_ASME, 0.169),
    (HeadType.KLOPPER, 0.194), (HeadType.KORBBOGEN, 0.254),
])
def test_head_depths(ht, ratio):
    p = head_profile(ht, 2000)
    assert p.depth / 2000 == pytest.approx(ratio, abs=0.003)


def test_head_volumes_exact():
    assert head_profile(HeadType.ELLIPSOIDAL_2_1, 2000).volume() == pytest.approx(math.pi * 2000 ** 3 / 24, rel=2e-3)
    assert head_profile(HeadType.HEMISPHERICAL, 2000).volume() == pytest.approx(2 / 3 * math.pi * 1000 ** 3, rel=2e-3)


def test_outer_ellipsoidal_depth():
    assert outer_profile(HeadType.ELLIPSOIDAL_2_1, 2000, 12).depth == pytest.approx(512)



import pytest

from vellum.core.contrato import muestras as samples
from vellum.core.contrato import esquema as S
from vellum.core.contrato import unidades as U


@pytest.mark.parametrize("txt,prefer,expected", [
    ("1500", "thousands", 1500), ("1.500", "thousands", 1500), ("1,500", "thousands", 1500),
    ("1.500", "decimal", 1.5), ("1,5", "thousands", 1.5), ("1.500,5", "thousands", 1500.5),
    ("1,500.5", "thousands", 1500.5), ("1 500", "thousands", 1500), ("-25", "thousands", -25),
    ("1.2345", "thousands", 1.2345), ("1,23456", "decimal", 1.23456),
    ("1.234,56789", "thousands", 1234.56789),
    ("1 1/2", "thousands", 1.5), ("3/4", "thousands", 0.75), ("0.5", "thousands", 0.5),
])
def test_parse_number(txt, prefer, expected):
    assert U.parse_number(txt, prefer=prefer) == pytest.approx(expected)


@pytest.mark.parametrize("txt,si", [
    ("1500 mm", 1.5), ("1.5 m", 1.5), ("Ø1500", 1.5), ("10 barg", 1e6), ("150 °C", 150.0),
    ("1.2345 m", 1.2345), ("2 in", 0.0508), ("25 t", 25000.0), ('6"', 0.1524),
])
def test_parse_quantity(txt, si):
    q = U.parse_quantity(txt, default_unit="mm")
    assert q.si_value == pytest.approx(si)


def test_format_number_roundtrip():
    for style in ("plain", "es", "en", "space"):
        assert U.parse_number(U.format_number(12500, style)) == 12500


def test_quantity_checks_dimension():
    with pytest.raises(ValueError):
        S.Length(value=10, unit="kg")
    assert S.length(1.5, "m").si_value == 1.5
    assert S.temperature(32, "°F").si_value == pytest.approx(0.0)
    assert S.pressure(10, "barg").to("bar") == pytest.approx(10)


def test_flatten_and_paths(vessel):
    flat = S.flatten(vessel)
    assert "nozzles[N3].elevation" in flat
    assert S.get_path(vessel, "nozzles[N3].elevation").value == 4200
    S.set_path(vessel, "nozzles[N3].elevation", S.length(4400))
    assert vessel.nozzle("N3").elevation.value == 4400
    assert S.element_key("nozzles[N3].elevation") == "NOZZLE:N3"
    assert S.element_key("support.skirt.height") == "SKIRT"


def test_duplicate_marks_rejected(vessel):
    data = vessel.model_dump()
    data["nozzles"].append(data["nozzles"][0])
    with pytest.raises(ValueError):
        S.EquipmentModel.model_validate(data)


def test_json_roundtrip_and_hash(any_sample):
    js = S.canonical_json(any_sample)
    back = S.EquipmentModel.model_validate_json(js)
    assert S.canonical_json(back) == js
    assert S.content_hash(back) == S.content_hash(any_sample)


def test_hash_ignores_traces(vessel):
    h = S.content_hash(vessel)
    vessel.shell.inside_diameter.confidence = 0.1
    vessel.revision.letter = S.text("Z")
    assert S.content_hash(vessel) == h
    vessel.shell.inside_diameter = S.length(2100)
    assert S.content_hash(vessel) != h


def test_samples_have_sources():
    for m in samples.all_samples():
        for p, f in S.flatten(m).items():
            if f.value is not None and f.method != S.Method.INFERRED:
                assert f.source is not None and f.source.word_ids, p

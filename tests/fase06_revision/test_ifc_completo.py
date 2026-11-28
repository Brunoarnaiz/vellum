"""IfcDiff sobre el IFC del motor: sin cambios → vacío; revisión → añadidos y geometría.

Viene de hack-tc03: ``tests/test_ifcdiff.py`` (la CLI es ``python -m vellum revision``).
"""
import pytest

pytest.importorskip("ifcdiff")

from vellum.core.contrato import muestras as samples  # noqa: E402
from vellum.core.contrato import esquema as S  # noqa: E402
from vellum.fase06_revision.cli import main  # noqa: E402
from vellum.fase06_revision.delta.ifc_completo import ifcdiff  # noqa: E402
from vellum.fase04_motor_ifc.ifc import write_ifc  # noqa: E402

TS = "2026-11-25T00:00:00"


def test_same_model_no_changes(vessel):
    rep = ifcdiff(write_ifc(vessel, timestamp=TS), write_ifc(samples.vertical_vessel(), timestamp=TS))
    assert rep.empty, rep.to_markdown()


def test_revision_detects_geometry_and_added(vessel, tmp_path):
    write_ifc(vessel, tmp_path / "a.ifc", timestamp=TS)
    vessel.nozzle("N3").elevation = S.length(4500)
    vessel.nozzles.append(samples._nz("N9", 2, 300, "NUEVA", elev=5000, orient=200, proj=1200))
    write_ifc(vessel, tmp_path / "b.ifc", timestamp=TS)

    rep = ifcdiff(tmp_path / "a.ifc", tmp_path / "b.ifc")
    assert [e["tag"] for e in rep.added if e["ifc_class"] == "IfcPipeFitting"] == ["NOZZLE:N9"]
    assert not rep.removed
    n3 = next(c for c in rep.changed if c.tag == "NOZZLE:N3")
    assert "geometría" in n3.what
    assert "N3" in rep.to_markdown()

    assert main(["ifcdiff", str(tmp_path / "a.ifc"), str(tmp_path / "b.ifc"), "--check"]) == 1
    assert main(["ifcdiff", str(tmp_path / "a.ifc"), str(tmp_path / "a.ifc"), "--check"]) == 0


def test_filter_only_nozzles(vessel):
    a = write_ifc(vessel, timestamp=TS)
    vessel.nozzle("N3").elevation = S.length(4500)
    rep = ifcdiff(a, write_ifc(vessel, timestamp=TS), filter_elements="IfcPipeFitting")
    assert rep.changed and all(c.ifc_class == "IfcPipeFitting" for c in rep.changed)


def _other_source(model):
    """Mismo equipo leído de otro PDF: cambia documento, página y cajas, no la ingeniería."""
    for f in S.flatten(model).values():
        if f.source is not None:
            f.source.doc = "OTRO-GA-REV2.pdf"
            f.source.page = (f.source.page or 1) + 1
            f.source.boxes = [S.Box(x0=b.x0 + 10, y0=b.y0 + 10, x1=b.x1 + 10, y1=b.y1 + 10) for b in f.source.boxes]
            f.confidence = 0.5
    return model


def test_traceability_only_is_not_a_change(vessel):
    a = write_ifc(vessel, timestamp=TS)
    b = write_ifc(_other_source(samples.vertical_vessel()), timestamp=TS)
    assert ifcdiff(a, b).empty, ifcdiff(a, b).to_markdown()
    traced = ifcdiff(a, b, include_traceability=True)
    assert traced.changed and all(p["pset"] == "GA2M_Traceability" for c in traced.changed for p in c.properties)


def test_engineering_change_survives_with_new_source(vessel):
    a = write_ifc(vessel, timestamp=TS)
    v2 = _other_source(samples.vertical_vessel())
    v2.nozzle("N3").elevation = S.length(4500)
    rep = ifcdiff(a, write_ifc(v2, timestamp=TS))
    assert {c.tag for c in rep.changed} == {"V-101", "NOZZLE:N3"}
    assert all(p["pset"] != "GA2M_Traceability" for c in rep.changed for p in c.properties)
    n3 = next(c for c in rep.changed if c.tag == "NOZZLE:N3")
    assert "geometría" in n3.what
    assert any(p["property"] == "FaceZ_mm" and p["after"] == 4500.0 for p in n3.properties)


def test_markdown_cells_are_short(vessel):
    a = write_ifc(vessel, timestamp=TS)
    vessel.nozzle("N3").elevation = S.length(4500)
    md = ifcdiff(a, write_ifc(vessel, timestamp=TS)).to_markdown()
    assert all(len(cell.strip()) <= 41 for line in md.splitlines() if line.startswith("|")
               for cell in line.strip("|").split(" | "))


def test_config_and_extra_ignored_psets(vessel):
    from vellum.fase06_revision.delta.ifc_completo import traceability_psets
    import yaml

    from vellum.fase06_revision.delta.semantica import TOL_PATH, Tolerances

    assert "GA2M_Traceability" in traceability_psets()
    # la sección ifcdiff del YAML no rompe el diff semántico (sin la caché de default())
    Tolerances.model_validate(yaml.safe_load(TOL_PATH.read_text(encoding="utf-8")))
    a = write_ifc(vessel, timestamp=TS)
    vessel.nozzle("N3").elevation = S.length(4500)
    b = write_ifc(vessel, timestamp=TS)
    rep = ifcdiff(a, b, ignore_psets=["GA2M_Nozzle", "GA2M_Equipment"])
    assert {c.tag for c in rep.changed} == {"NOZZLE:N3"}  # el equipo solo cambiaba en psets ignorados
    assert rep.changed[0].what == ["geometría"]

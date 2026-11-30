"""Escritura del IFC: determinismo, GUID estables entre revisiones, jerarquía, trazabilidad, materiales, faults y
puertos de piping.

Viene de hack-tc03: ``tests/test_ifc.py`` y los casos del escritor de ``tests/test_ifc_tables_inspector.py``. La
validación (G08/G09) de estos IFC se prueba en ``tests/fase05_validacion_ifc``.
"""
import json

import ifcopenshell.util.element as ue
import pytest

from vellum.core.contrato import esquema as S
from vellum.core.contrato import muestras as samples
from vellum.core.contrato.guids import element_guid
from vellum.fase04_motor_ifc.faults import detect_faults
from vellum.fase04_motor_ifc.ifc import GENERATOR, export_component_map, export_piping_ports, write_ifc

TS = "2026-11-25T00:00:00"


@pytest.mark.parametrize("schema", ["IFC4", "IFC4X3"])
def test_writes_both_schemas(any_sample, schema, tmp_path):
    f = write_ifc(any_sample, tmp_path / "x.ifc", schema=schema, timestamp=TS)
    assert f.schema_identifier.startswith(schema)
    assert (tmp_path / "x.ifc").stat().st_size > 0


def test_deterministic_file(vessel, tmp_path):
    write_ifc(vessel, tmp_path / "a.ifc", timestamp=TS)
    write_ifc(samples.vertical_vessel(), tmp_path / "b.ifc", timestamp=TS)
    assert (tmp_path / "a.ifc").read_text() == (tmp_path / "b.ifc").read_text()


def test_header_says_vellum(vessel):
    f = write_ifc(vessel, timestamp=TS)
    assert f.header.file_name.originating_system == GENERATOR and GENERATOR.startswith("Vellum ")
    assert ue.get_psets(f.by_type("IfcTank")[0])["GA2M_Equipment"]["Generator"] == GENERATOR


def test_guids_stable_across_revisions(vessel):
    a = write_ifc(vessel, timestamp=TS)
    vessel.nozzle("N3").elevation = S.length(4500)
    vessel.nozzles.append(samples._nz("N9", 2, 300, "NUEVA", elev=5000, orient=200, proj=1200))
    b = write_ifc(vessel, timestamp=TS)
    ga = {e.Tag: e.GlobalId for e in a.by_type("IfcElement") if getattr(e, "Tag", None)}
    gb = {e.Tag: e.GlobalId for e in b.by_type("IfcElement") if getattr(e, "Tag", None)}
    assert all(gb[k] == v for k, v in ga.items())
    assert ga["NOZZLE:N3"] == element_guid("V-101", "NOZZLE:N3")
    assert "NOZZLE:N9" in gb


def test_hierarchy_and_traceability(vessel):
    f = write_ifc(vessel, timestamp=TS)
    tank = f.by_type("IfcTank")[0]
    assert tank.PredefinedType == "PRESSUREVESSEL"
    assert ue.get_container(tank).is_a("IfcSite")
    parts = [p for p in ue.get_decomposition(tank) if p.is_a("IfcElement") and not p.is_a("IfcPort")]
    assert {p.Tag for p in parts} >= {"SHELL", "HEAD:TOP", "HEAD:BOTTOM", "SKIRT", "BASE_RING", "NOZZLE:N1"}
    n1 = next(p for p in parts if p.Tag == "NOZZLE:N1")
    tr = ue.get_psets(n1)["GA2M_Traceability"]
    fields = json.loads(tr["Fields"])
    assert fields["nozzles[N1].elevation"]["v"] == 6500
    assert fields["nozzles[N1].elevation"]["doc"].startswith("SYNTH-GA")
    assert fields["nozzles[N1].elevation"]["w"]
    ports = [p for r in tank.IsNestedBy for p in r.RelatedObjects]
    assert len(ports) == len(vessel.nozzles)
    design = ue.get_psets(tank)["GA2M_DesignData"]
    assert design["DesignPressure"] == pytest.approx(1e6)


def test_pump_classes():
    f = write_ifc(samples.pump(), timestamp=TS)
    assert f.by_type("IfcPump") and f.by_type("IfcElectricMotor")


def test_faults_materials_and_pid_ports(tmp_path):
    m = samples.vertical_vessel("V-201")
    m.design.material_heads = S.text("SA-516 Gr.60N")
    m.design.material_nozzles = S.text("SA-105N")
    m.design.material_skirt = S.text("SA-285-C")
    m.nozzles[0].service = S.text("KX-H-0003 REBOILER RETURN")
    m.nozzles[2].service = S.text("KX-P-0005A/B MINIMUM FLOW RETURN")
    m.nozzles[0].elevation.confidence = 0.2      # fuerza un fault (confianza baja)

    rep = detect_faults(m)
    assert any(f.field == "nozzles[N1].elevation" for f in rep.faults)
    f = write_ifc(m, tmp_path / "v201.ifc", timestamp=TS, fault_report=rep)

    mats = {mat.Name for mat in f.by_type("IfcMaterial")}
    assert {"SA-516 Gr.70", "SA-516 Gr.60N", "SA-105N", "SA-285-C"} <= mats

    tank = f.by_type("IfcTank")[0]
    eq_ps = ue.get_psets(tank)["GA2M_Equipment"]
    assert eq_ps["OpenFaultCount"] == len([x for x in rep.faults if x.status.value == "abierto"])
    n1 = next(el for el in ue.get_decomposition(tank) if getattr(el, "Tag", None) == "NOZZLE:N1")
    tr_n1 = ue.get_psets(n1)["GA2M_Traceability"]
    assert tr_n1["FaultCount"] >= 1
    assert any(item["field"] == "nozzles[N1].elevation" for item in json.loads(tr_n1["Faults"]))

    ports_by_name = {pt.Name: ue.get_psets(pt)["GA2M_Port"] for pt in f.by_type("IfcDistributionPort")}
    assert ports_by_name["N1"]["ConnectedEquipmentTag"] == "KX-H-0003"
    assert ports_by_name["N3"]["ConnectedEquipmentTag"] == "KX-P-0005A/B"
    assert ports_by_name["N1"]["DirX"] == pytest.approx(1.0)
    assert ports_by_name["N1"]["Facing"] == "RF"

    cmap = export_component_map(f, "art-1")
    assert any(r["component_id"] == "NOZZLE:N1" and r["port_global_id"] for r in cmap)
    assert any(r["component_id"] == "ROOT" for r in cmap)


@pytest.mark.parametrize("schema", ["IFC4", "IFC4X3"])
def test_nozzle_piping_axis_line_and_standard_port_pset(vessel, schema):
    f = write_ifc(vessel, schema=schema, timestamp=TS)
    ports = f.by_type("IfcDistributionPort")
    assert len(ports) == len(vessel.nozzles)
    for port in ports:
        reps = port.Representation.Representations      # eje Curve3D saliente desde la cara de brida
        assert len(reps) == 1
        assert reps[0].RepresentationIdentifier == "Axis" and reps[0].RepresentationType == "Curve3D"
        poly = reps[0].Items[0]
        assert poly.is_a("IfcPolyline") and len(poly.Points) == 2
        assert tuple(poly.Points[0].Coordinates) == (0.0, 0.0, 0.0)
        assert poly.Points[1].Coordinates[2] >= 150.0
        psets = ue.get_psets(port)
        gp = psets["GA2M_Port"]
        assert gp["ConnectionKey"] == f"{vessel.tag_value}:{port.Name}:PORT"
        assert gp["ConnectionType"] == "FLANGED"
        assert gp["BoltHolesStraddleCenterline"] is True
        assert gp["PipingAxisLength_mm"] >= 150.0
        assert isinstance(gp["DN"], int) and gp["DN"] > 0
        sp = psets["Pset_DistributionPortTypePipe"]
        assert sp["NominalDiameter"] > 0
        assert sp["OuterDiameter"] > sp["InnerDiameter"] > 0
        assert sp["WallThickness"] > 0
    assert len(export_piping_ports(f)) == len(vessel.nozzles)

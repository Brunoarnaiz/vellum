"""Revisión anterior en la compilación: el delta entra en el IFC y en ``artifact_id``, ``model_diff.ifc`` sale junto al
IFC y se sube con él, y el IFC de la revisión anterior se toma del artefacto o se escribe desde su modelo.

Viene de hack-tc03: la parte de ``previous_model`` de ``compile_and_inspect_bundle`` (``tests/test_ifc_tables_inspector.py``,
``test_rev1_to_rev2_visual_diff_and_gold_table``). El delta lo calcula la fase 06; aquí entra ya hecho.
"""
import ifcopenshell
import ifcopenshell.util.element as ue
import pytest

from vellum.core.almacen import AlmacenLocal
from vellum.core.contrato import capas
from vellum.core.contrato import esquema as S
from vellum.core.contrato import muestras as samples
from vellum.fase04_motor_ifc.cambios import escribir_ifc_cambios, ifc_revision_anterior
from vellum.fase04_motor_ifc.compilacion import compilar, compilar_version, guardar_compilacion
from vellum.fase06_revision.delta import delta_revision

TS = "2026-11-25T00:00:00"


def _revs():
    rev1 = samples.vertical_vessel("V-REV")
    rev1.rev = "1"
    rev2 = rev1.model_copy(deep=True)
    rev2.rev = "2"
    rev2.nozzle("N1").elevation = S.length(6900)
    rev2.nozzles = [n for n in rev2.nozzles if n.key != "N2"]
    rev2.nozzles.append(samples._nz("N9", 4, 300, "NUEVA CONEXION", elev=5200, orient=45, proj=1350))
    return rev1, rev2


@pytest.fixture
def comp(tmp_path):
    rev1, rev2 = _revs()
    return compilar(rev2, snapshot_id="SNAP-REV2", out_dir=tmp_path / "ifc", timestamp=TS, previous_model=rev1,
                    revision_delta=delta_revision(rev1, rev2))


def test_la_revision_anterior_entra_en_el_artifact_id_y_el_delta_en_el_ifc(comp, tmp_path):
    rev1, rev2 = _revs()
    sin = compilar(rev2, snapshot_id="SNAP-REV2", out_dir=tmp_path / "otro", timestamp=TS)
    assert comp.artifact_id != sin.artifact_id
    assert comp.artifact_id == compilar(rev2, snapshot_id="SNAP-REV2", out_dir=tmp_path / "hash", timestamp=TS,
                                        previous_content_hash=S.content_hash(rev1)).artifact_id
    f = ifcopenshell.open(comp.ifc_path)            # el fichero vivo mientras se usan sus entidades
    tank = f.by_type("IfcTank")[0]
    eq = ue.get_psets(tank)["GA2M_RevisionDiff"]
    assert (eq["PreviousRevision"], eq["CurrentRevision"], eq["HasEngineeringChanges"]) == ("1", "2", True)
    partes = {getattr(el, "Tag", None): el for el in ue.get_decomposition(tank)}
    n1 = ue.get_psets(partes["NOZZLE:N1"])["GA2M_RevisionDiff"]
    assert n1["ChangeStatus"] == "MODIFIED" and n1["Disciplines"]           # delta_revision pone las disciplinas
    assert ue.get_psets(partes["NOZZLE:N9"])["GA2M_RevisionDiff"]["ChangeStatus"] == "ADDED"


def test_ifc_de_cambios_con_fantasmas_y_su_clave(comp):
    p = escribir_ifc_cambios(comp)
    assert p.name == "model_diff.ifc" and p.exists() and str(p) == comp.diff_ifc_path
    assert comp.diff_uri == f"SNAP-REV2/{comp.artifact_id}/model_diff.ifc"
    f = ifcopenshell.open(str(p))
    fantasmas = {g.Tag: ue.get_psets(g)["GA2M_RevisionDiff"] for g in f.by_type("IfcBuildingElementProxy")}
    assert fantasmas["PREV:NOZZLE:N2"]["ChangeStatus"] == "REMOVED"
    assert fantasmas["PREV:NOZZLE:N1"]["ChangeStatus"] == "PREVIOUS_POSITION"


def test_sin_revision_anterior_no_hay_ifc_de_cambios(vessel, tmp_path):
    c = compilar(vessel, snapshot_id="S", out_dir=tmp_path, timestamp=TS)
    with pytest.raises(ValueError, match="revisión anterior"):
        escribir_ifc_cambios(c)
    with pytest.raises(ValueError, match="revisión anterior"):
        ifc_revision_anterior(c)


def test_ifc_anterior_del_artefacto_o_escrito_desde_su_modelo(comp, tmp_path):
    escrito = ifc_revision_anterior(comp, tmp_path / "no-existe.ifc")
    tank = escrito.by_type("IfcTank")[0]
    assert "NOZZLE:N2" in {getattr(el, "Tag", None) for el in ue.get_decomposition(tank)}   # es la rev 1
    guardado = tmp_path / "anterior.ifc"
    escrito.write(str(guardado))
    leido = ifc_revision_anterior(comp, guardado)
    assert leido.by_type("IfcTank")[0].GlobalId == tank.GlobalId


def test_guardar_compilacion_sube_el_ifc_de_cambios(comp, tmp_path):
    db = AlmacenLocal(tmp_path / "almacen")
    escribir_ifc_cambios(comp)
    guardar_compilacion(db, comp, informes=False)
    assert sorted(k for k, _ in db.listar("ifc")) == sorted([comp.uri, comp.diff_uri])


def test_compilar_version_con_revision_anterior(tmp_path, ejemplo):
    db = AlmacenLocal(tmp_path / "almacen")
    modelo = ejemplo("EJ-V-0001_rev1.modelo")
    db.guardar("equipment", [{"equipment_id": "EQ-1", "tag": "EJ-V-0001", "profile_id": "STATIC_VESSEL"}],
               "equipment_id")
    db.guardar("validated_extractions", [{
        "validated_extraction_id": "vx-2", "equipment_id": "EQ-1", "tag": "EJ-V-0001", "rev": 2,
        "profile_id": "STATIC_VESSEL", "payload": modelo, "json_sha256": capas.model_sha256(modelo),
        "status": "VALIDATED", "created_at": "2026-11-26T00:00:00+00:00"}], "validated_extraction_id")
    anterior = samples.vertical_vessel("EJ-V-0001")
    vistos = []
    c = compilar_version(db, "VALIDATED", "vx-2", out_dir=tmp_path / "out", timestamp=TS, guardar=False,
                         revision_anterior=anterior,
                         diferenciar=lambda a, m: vistos.append((a.tag_value, m.tag_value)) or delta_revision(a, m))
    assert vistos == [("EJ-V-0001", "EJ-V-0001")]
    assert c.previous_model is anterior and c.revision_delta is not None
    sin = compilar_version(db, "VALIDATED", "vx-2", out_dir=tmp_path / "out2", timestamp=TS, guardar=False)
    assert sin.revision_delta is None and sin.artifact_id != c.artifact_id

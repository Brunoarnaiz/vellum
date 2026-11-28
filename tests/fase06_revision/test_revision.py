"""Delta de una compilación con la revisión anterior: la fila de ``revision_diffs`` (encaja en la tabla de Supabase),
el BCF y los informes en el bucket ``reports``, y el IFC de cambios válido.

Viene de hack-tc03: ``test_rev1_to_rev2_visual_diff_and_gold_table`` de ``tests/test_ifc_tables_inspector.py``. Aquí
el encadenado lo hace la prueba: la fase 04 compila y escribe el IFC de cambios, la 05 valida y la 06 compara.
"""
import ifcopenshell
import pytest

from vellum.core.almacen import AlmacenLocal
from vellum.core.contrato import esquema as S
from vellum.core.contrato import muestras as samples
from vellum.fase04_motor_ifc.cambios import escribir_ifc_cambios, ifc_revision_anterior
from vellum.fase04_motor_ifc.compilacion import compilar, guardar_compilacion
from vellum.fase04_motor_ifc.geometria import build_assembly
from vellum.fase05_validacion_ifc.controles import validar
from vellum.fase05_validacion_ifc.g08_esquema import validate_ifc
from vellum.fase06_revision.delta import comparar, delta_revision, guardar_delta, write_bcf
from vellum.fase06_revision.delta.revision import INFORMES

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
def cadena(tmp_path):
    rev1, rev2 = _revs()
    comp = compilar(rev2, snapshot_id="SNAP-REV2", extraction_id="EXT-REV2", out_dir=tmp_path / "ifc", timestamp=TS,
                    equipment_id="EQ-REV", previous_model=rev1, revision_delta=delta_revision(rev1, rev2))
    v = validar(comp.ifc_path, comp.model, comp.assembly, artifact_id=comp.artifact_id,
                fault_report=comp.fault_report, timestamp=comp.created_at, equipment_id="EQ-REV")
    escribir_ifc_cambios(comp, v.fault_report)
    d = comparar(comp.model, rev1, comp.revision_delta, ifc=comp.ifc_path, ifc_previo=ifc_revision_anterior(comp),
                 assembly=build_assembly(comp.model), artifact_id=comp.artifact_id, previous_artifact_id="ART-REV1",
                 carpeta=comp.uri.rsplit("/", 1)[0], compared_at=comp.created_at, diff_ifc_uri=comp.diff_uri,
                 equipment_id="EQ-REV", out_dir=tmp_path / "rep")
    return comp, v, d


def test_rev1_a_rev2_fila_e_informes(cadena):
    comp, v, d = cadena
    assert v.status == "VALIDATED"
    fila = d.revision_diff
    assert (fila["rev_from"], fila["rev_to"], fila["has_changes"], fila["previous_artifact_id"]) == ("1", "2", True,
                                                                                                    "ART-REV1")
    carpeta = f"SNAP-REV2/{comp.artifact_id}"
    assert (fila["diff_ifc_uri"], fila["bcf_uri"]) == (f"{carpeta}/model_diff.ifc", f"{carpeta}/changes.bcf")
    assert fila["n_changes_total"] >= fila["n_root_causes"] >= 1 and fila["equipment_id"] == "EQ-REV"
    # jsonb: objetos, no texto
    assert isinstance(fila["changes_json"], dict) and fila["summary_json"]["headline"] == fila["headline"]
    assert {"added", "removed", "moved", "properties"} <= set(fila["ifc_diff_json"])
    assert any("N9" in n for n in d.ifc_diff["added"])
    assert set(d.ficheros) == {"changes.bcf", *INFORMES}


def test_el_ifc_de_cambios_pasa_g08_y_g09(cadena):
    comp, _, _ = cadena
    val = validate_ifc(comp.diff_ifc_path, ids=True)
    assert val.schema_errors == [] and val.ok, val.to_markdown()


def test_la_fila_encaja_en_revision_diffs_y_los_informes_van_a_reports(cadena, tmp_path):
    comp, _, d = cadena
    db = AlmacenLocal(tmp_path / "almacen")        # rechaza columnas que no estén en supabase/migrations
    guardar_compilacion(db, comp)
    guardar_delta(db, d)
    guardar_delta(db, d)                           # idempotente
    assert [r["diff_id"] for r in db.leer("revision_diffs")] == [d.diff_id]
    carpeta = f"SNAP-REV2/{comp.artifact_id}"
    assert sorted(k for k, _ in db.listar("ifc")) == [f"{carpeta}/model.ifc", f"{carpeta}/model_diff.ifc"]
    assert {"changes.bcf", *INFORMES} <= {k.rsplit("/", 1)[1] for k, _ in db.listar("reports")}


def test_diff_id_determinista_y_sin_artefacto_anterior_usa_el_hash(cadena, tmp_path):
    comp, _, d = cadena
    rev1, _ = _revs()
    otra = comparar(comp.model, rev1, comp.revision_delta, ifc=comp.ifc_path, ifc_previo=ifc_revision_anterior(comp),
                    assembly=build_assembly(comp.model), artifact_id=comp.artifact_id,
                    previous_artifact_id="ART-REV1", carpeta="x", compared_at=comp.created_at, out_dir=tmp_path / "b")
    assert otra.diff_id == d.diff_id
    sin = comparar(comp.model, rev1, comp.revision_delta, ifc=comp.ifc_path, ifc_previo=ifc_revision_anterior(comp),
                   assembly=build_assembly(comp.model), artifact_id=comp.artifact_id, previous_artifact_id=None,
                   carpeta="x", compared_at=comp.created_at, out_dir=tmp_path / "c")
    assert sin.diff_id != d.diff_id and sin.revision_diff["previous_artifact_id"] is None


def test_delta_revision_pone_las_disciplinas_que_luego_resume(vessel):
    _, b = _revs()
    b.tag = vessel.tag
    d = delta_revision(vessel, b)
    assert d.changes and all(c.disciplines for c in d.changes)


def test_el_bcf_necesita_el_assembly(vessel, tmp_path):
    d = delta_revision(vessel, vessel)
    with pytest.raises(ValueError, match="Assembly"):
        write_bcf(d, vessel, tmp_path / "x.bcf", assembly=None)


def test_comparar_lee_el_ifc_del_fichero(cadena, tmp_path):
    comp, _, d = cadena
    rev1, _ = _revs()
    f = ifcopenshell.open(comp.ifc_path)
    con_fichero = comparar(comp.model, rev1, comp.revision_delta, ifc=f, ifc_previo=ifc_revision_anterior(comp),
                           assembly=build_assembly(comp.model), artifact_id=comp.artifact_id,
                           previous_artifact_id="ART-REV1", carpeta="x", compared_at=comp.created_at,
                           out_dir=tmp_path / "d")
    assert con_fichero.ifc_diff == d.ifc_diff

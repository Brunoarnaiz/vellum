"""Publicación: una fila por equipo y revisión en ``ifc_models``, de la versión vigente del JSON y solo si pasó los
controles.

Viene de hack-tc03: ``tests/test_ifc_publication.py`` (allí sobre las vistas SQL de 0404 y la cola ``ops.ifc_jobs``;
aquí sobre el almacén y sin cola, así que los casos de «motor vigente» de la cola llegan con el orquestador).
"""
import pytest

from vellum.core.almacen import AlmacenLocal
from vellum.fase05_validacion_ifc.publicacion import artefacto_vigente, publicar, version_vigente


class Lago:
    """Versiones, artefactos y resultados de controles mínimos en el almacén local."""

    def __init__(self, raiz):
        self.db = AlmacenLocal(raiz)

    def version(self, json_id="V1", *, equipment="EQ", rev=1, when="2026-11-01T00:00:00+00:00", modified=False,
                parent="V1", status="VALIDATED"):
        if modified:
            self.db.guardar("modified_extractions", [{
                "modification_id": json_id, "validated_extraction_id": parent, "equipment_id": equipment,
                "tag": "TAG", "rev": rev, "json_sha256": f"sha-{json_id}", "modified_at": when}], "modification_id")
        else:
            self.db.guardar("validated_extractions", [{
                "validated_extraction_id": json_id, "equipment_id": equipment, "tag": "TAG", "rev": rev,
                "json_sha256": f"sha-{json_id}", "status": status, "created_at": when}], "validated_extraction_id")

    def artefacto(self, art="A1", *, json_id="V1", equipment="EQ", rev=1, when="2026-11-02T00:00:00+00:00",
                  status="VALIDATED", g11="SKIPPED_REFERENCE_UNAVAILABLE", g10=("PASS",), schema_valid=True,
                  ids_valid=True):
        self.db.guardar("ifc_artifacts", [{
            "artifact_id": art, "equipment_id": equipment, "snapshot_id": json_id, "extraction_id": "V1",
            "tag": "TAG", "rev": str(rev), "uri": f"{json_id}/{art}/model.ifc", "sha256": "sha-ifc",
            "ifc_schema": "IFC4", "compiler_version": "motor1", "schema_valid": schema_valid,
            "ids_valid": ids_valid, "status": status, "created_at": when}], "artifact_id")
        self.db.guardar("ifc_inspections", [{
            "artifact_id": art, "equipment_id": equipment, "component_id": f"C{i}", "check_code": "X",
            "tolerance": 1.0, "result": r} for i, r in enumerate(g10)], ["artifact_id", "component_id", "check_code"])
        if g11 is not None:
            self.db.guardar("reference_comparisons", [{"artifact_id": art, "equipment_id": equipment, "status": g11,
                                                       "metrics": {}}], "artifact_id")
        return art

    def publicados(self):
        return sorted((m["equipment_id"], m["rev"], m["artifact_id"]) for m in self.db.leer("ifc_models"))


@pytest.fixture
def lago(tmp_path):
    return Lago(tmp_path / "almacen")


def test_publica_una_version_y_conserva_el_crudo_rechazado(lago):
    lago.version()
    old = lago.artefacto()
    assert publicar(lago.db, "EQ", 1) == {"artifact_id": old, "publicado": True, "motivo": None}
    assert lago.publicados() == [("EQ", "1", old)]
    # una modificación nueva cuya compilación sale rechazada retira la publicación anterior
    lago.version("M1", when="2026-11-03T00:00:00+00:00", modified=True)
    lago.artefacto("A2", json_id="M1", when="2026-11-04T00:00:00+00:00", status="REJECTED")
    res = publicar(lago.db, "EQ", 1)
    assert (res["artifact_id"], res["publicado"], res["motivo"]) == ("A2", False, "estado REJECTED")
    assert lago.publicados() == [] and len(lago.db.leer("ifc_artifacts")) == 2   # el historial se conserva


def test_modificacion_sin_compilar_invalida_inmediatamente_y_gana_empate(lago):
    lago.version(when="2026-11-01T00:00:00+00:00")
    lago.artefacto()
    publicar(lago.db, "EQ", 1)
    lago.version("M1", when="2026-11-01T00:00:00+00:00", modified=True)
    assert version_vigente(lago.db, "EQ", 1)["json_id"] == "M1"
    assert publicar(lago.db, "EQ", 1)["motivo"] == "sin compilación de la versión vigente"
    assert lago.publicados() == []


def test_cuenta_la_compilacion_mas_reciente_de_la_version(lago):
    lago.version()
    lago.artefacto("A1", when="2026-11-02T00:00:00+00:00")
    lago.artefacto("A2", when="2026-11-05T00:00:00+00:00", status="DRAFT")
    assert artefacto_vigente(lago.db, "EQ", 1)["artifact_id"] == "A2"
    assert not publicar(lago.db, "EQ", 1)["publicado"]       # un motor nuevo en DRAFT no rescata el anterior


@pytest.mark.parametrize("g11", ["FAIL", "REFERENCE_UNREADABLE", None])
def test_g11_y_controles_ausentes_impiden_publicacion(lago, g11):
    lago.version()
    lago.artefacto(g11=g11)
    res = publicar(lago.db, "EQ", 1)
    assert not res["publicado"] and res["motivo"].startswith("G11")


@pytest.mark.parametrize("g11", ["PASS", "SKIPPED_REFERENCE_UNAVAILABLE", "REFERENCE_INCOMPATIBLE"])
def test_g11_admite_sin_referencia_o_incompatible(lago, g11):
    lago.version()
    lago.artefacto(g11=g11)
    assert publicar(lago.db, "EQ", 1)["publicado"]


@pytest.mark.parametrize("kw,motivo", [
    ({"g10": ("PASS", "FAIL")}, "G10: inspección con fallos"),
    ({"g10": ()}, "G10: sin inspección"),
    ({"schema_valid": None}, "G08: esquema no válido o sin validar"),
    ({"ids_valid": False}, "G09: IDS no cumplido o sin validar"),
    ({"status": "DRAFT"}, "estado DRAFT"),
])
def test_cada_control_bloquea(lago, kw, motivo):
    lago.version()
    lago.artefacto(**kw)
    assert publicar(lago.db, "EQ", 1)["motivo"] == motivo


def test_revisiones_y_equipos_se_publican_por_separado(lago):
    lago.version()
    lago.artefacto()
    lago.version("V2", rev=2, when="2026-11-03T00:00:00+00:00")
    lago.artefacto("A2", json_id="V2", rev=2, when="2026-11-04T00:00:00+00:00", status="REJECTED")
    lago.version("OTRO", equipment="EQ2")
    lago.artefacto("A3", json_id="OTRO", equipment="EQ2")
    for eq, rev in (("EQ", 1), ("EQ", 2), ("EQ2", 1)):
        publicar(lago.db, eq, rev)
    assert lago.publicados() == [("EQ", "1", "A1"), ("EQ2", "1", "A3")]   # la rev 2 rechazada no borra la rev 1


@pytest.mark.parametrize("status", ["REJECTED", "SUPERSEDED"])
def test_json_invalidado_retira_publicacion(lago, status):
    lago.version()
    lago.artefacto()
    publicar(lago.db, "EQ", 1)
    lago.db.actualizar("validated_extractions", [{"validated_extraction_id": "V1", "status": status}],
                       "validated_extraction_id")
    assert publicar(lago.db, "EQ", 1)["motivo"] == "sin compilación de la versión vigente"
    assert lago.publicados() == []


def test_json_nuevo_rechazado_no_rescata_json_viejo_de_la_misma_revision(lago):
    lago.version()
    lago.artefacto()
    publicar(lago.db, "EQ", 1)
    lago.version("V2", when="2026-11-03T00:00:00+00:00", status="REJECTED")
    assert not publicar(lago.db, "EQ", 1)["publicado"]
    assert lago.publicados() == []


def test_publicar_es_idempotente(lago):
    lago.version()
    lago.artefacto()
    publicar(lago.db, "EQ", 1)
    publicar(lago.db, "EQ", 1)
    assert lago.publicados() == [("EQ", "1", "A1")]

"""Tramo IFC del orquestador: cada versión del JSON (validated o modified) da su IFC, validado, comparado con la
revisión anterior y publicado si pasa los controles.

Viene de hack-tc03: ``tests/test_ifc_queue_worker.py`` y ``tests/test_ifc_jobs_conflicts.py``, allí sobre la cola
``ops.ifc_jobs`` en SQLite y aquí sobre el almacén local y con las órdenes al vuelo. Las pruebas de reservas, caducidad
y reintentos programados llegan con la cola; las de los conflictos entre versiones siguen aquí.
"""
import pytest

from vellum.core.almacen import AlmacenLocal
from vellum.core.contrato import muestras as samples
from vellum.core.orquestador.ifc import cli as ifc_cli
from vellum.core.orquestador.ifc import ejecutar, nueva_orden, pendientes, procesar, revision_anterior
from vellum.core.orquestador.ifc import proceso as P
from vellum.core.orquestador.ifc.ordenes import ordenar
from vellum.fase05_validacion_ifc.lectura import ports

EV = "motor-prueba"
VE = "ve-V101-r1"
TS = "2026-11-26T00:00:00"


def at(minutos: int) -> str:
    return f"2026-11-26T10:{minutos:02d}:00+00:00"


def _modelo(n1: float, rev: int) -> dict:
    m = samples.vertical_vessel().model_dump(mode="json")
    m["rev"] = str(rev)
    _set_n1(m, n1)
    return m


def _set_n1(m: dict, mm: float) -> None:
    el = next(n for n in m["nozzles"] if n["mark"]["value"] == "N1")["elevation"]
    el["value"], el["si_value"], el["unit"] = mm, mm / 1000.0, "mm"


class Lago:
    """Versiones del JSON en el almacén local: Alex (la inferencia) escribe validated y el chatbot, modified."""

    def __init__(self, raiz):
        self.db = AlmacenLocal(raiz)
        self.db.guardar("equipment", [{"equipment_id": "EQ-V101", "tag": "V-101", "profile_id": "STATIC_VESSEL"}],
                        "equipment_id")

    def alex(self, n1: float, *, ve: str = VE, rev: int = 1, when: str = at(0), status: str = "VALIDATED"):
        self.db.guardar("validated_extractions", [{
            "validated_extraction_id": ve, "equipment_id": "EQ-V101", "tag": "V-101", "rev": rev,
            "profile_id": "STATIC_VESSEL", "payload": _modelo(n1, rev), "json_sha256": f"sha-{ve}",
            "status": status, "created_at": when}], "validated_extraction_id")

    def chatbot(self, mod_id: str, base: str | None, n1: float, when: str, *, ve: str = VE):
        if base:
            fila = self.db.leer("modified_extractions", igual={"modification_id": base})[0]
        else:
            fila = self.db.leer("validated_extractions", igual={"validated_extraction_id": ve})[0]
        m = dict(fila["payload"])
        _set_n1(m, n1)
        self.db.guardar("modified_extractions", [{
            "modification_id": mod_id, "validated_extraction_id": ve, "base_modification_id": base,
            "equipment_id": "EQ-V101", "tag": "V-101", "rev": int(m["rev"]), "payload": m,
            "json_sha256": f"sha-{mod_id}", "modified_at": when}], "modification_id")

    def run(self, **kw):
        kw.setdefault("engine_version", EV)
        kw.setdefault("timestamp", TS)
        kw.setdefault("campos", False)
        return ejecutar(self.db, log=lambda _l: None, **kw)

    def artefacto(self, json_id: str) -> dict:
        (a,) = [a for a in self.db.leer("ifc_artifacts") if a["snapshot_id"] == json_id]
        return a

    def n1_en_ifc(self, json_id: str) -> float:
        (n1,) = [p for p in ports(self.db.bajar("ifc", self.artefacto(json_id)["uri"])) if p["name"] == "N1"]
        return round(float(n1["position"][2]), 3)


@pytest.fixture
def lago(tmp_path):
    return Lago(tmp_path / "almacen")


def test_una_orden_por_version_y_no_se_repite(lago):
    lago.alex(4800.0)
    lago.chatbot("M1", None, 4850.0, at(1))
    lago.chatbot("M2", None, 4900.0, at(2))            # otra rama sobre la misma base
    ords = pendientes(lago.db, engine_version=EV)
    assert {o["json_id"]: o["source_table"] for o in ords} == {VE: "VALIDATED", "M1": "MODIFIED", "M2": "MODIFIED"}
    assert {o["equipment_id"] for o in ords} == {"EQ-V101"} and len({o["ifc_job_id"] for o in ords}) == 3
    assert [o["ifc_job_id"] for o in pendientes(lago.db, engine_version=EV)] == [o["ifc_job_id"] for o in ords]
    res = lago.run()
    assert res["conteo"] == {"SUCCEEDED": 3}
    assert pendientes(lago.db, engine_version=EV) == [] and lago.run()["ordenes"] == 0


def test_cada_version_da_su_ifc_y_se_publica_la_vigente(lago):
    """4800 (Alex), 4850 y 4900 (dos ingenieros sobre la misma base): tres IFC, cada uno con su N1."""
    lago.alex(4800.0)
    lago.chatbot("M1", None, 4850.0, at(1))
    lago.chatbot("M2", None, 4900.0, at(2))
    lago.run()
    assert (lago.n1_en_ifc(VE), lago.n1_en_ifc("M1"), lago.n1_en_ifc("M2")) == (4800.0, 4850.0, 4900.0)
    arts = {a["snapshot_id"]: a for a in lago.db.leer("ifc_artifacts")}
    assert all(a["status"] == "VALIDATED" and a["compiler_version"] == EV for a in arts.values())
    assert {a["extraction_id"] for a in arts.values()} == {VE}           # trazabilidad al JSON original
    (pub,) = lago.db.leer("ifc_models")
    assert (pub["equipment_id"], pub["rev"], pub["snapshot_id"]) == ("EQ-V101", "1", "M2")   # la más reciente


def test_un_cambio_durante_la_compilacion_no_entra_en_ese_ifc(lago, monkeypatch):
    lago.alex(4800.0)
    lago.chatbot("M1", None, 4850.0, at(1))
    original = P.compilar_version

    def compila_y_mientras_cambia(db, source_table, json_id, **kw):
        if json_id == "M1":
            lago.chatbot("M3", "M1", 5000.0, at(3))       # llega en mitad de la compilación de M1
        return original(db, source_table, json_id, **kw)

    monkeypatch.setattr(P, "compilar_version", compila_y_mientras_cambia)
    lago.run()
    assert lago.n1_en_ifc("M1") == 4850.0
    monkeypatch.setattr(P, "compilar_version", original)
    assert [o["json_id"] for o in pendientes(lago.db, engine_version=EV)] == ["M3"]
    lago.run()
    assert lago.n1_en_ifc("M3") == 5000.0


def test_si_el_json_cambio_despues_de_calcular_la_orden_no_se_compila(lago):
    lago.alex(4800.0)
    lago.chatbot("M1", None, 4850.0, at(1))
    ords = {o["json_id"]: o for o in pendientes(lago.db, engine_version=EV)}
    lago.db.actualizar("modified_extractions", [{"modification_id": "M1", "json_sha256": "otro"}], "modification_id")
    r = procesar(lago.db, ords["M1"], timestamp=TS)
    assert (r.status, r.error_type, r.retryable) == ("FAILED", "HASH_MISMATCH", False)
    assert procesar(lago.db, ords[VE], timestamp=TS).status == "SUCCEEDED"
    assert [a["snapshot_id"] for a in lago.db.leer("ifc_artifacts")] == [VE]


def test_la_revision_anterior_sale_de_lo_compilado(lago):
    lago.alex(4800.0)
    lago.run()
    rev1 = lago.artefacto(VE)["artifact_id"]
    lago.alex(4850.0, ve="ve-V101-r2", rev=2, when=at(3))
    (orden,) = pendientes(lago.db, engine_version=EV)
    ant = revision_anterior(lago.db, orden)
    assert (ant.artifact_id, ant.json_id) == (rev1, VE)
    (r,) = lago.run()["resultados"]
    assert r["diff_id"] is not None
    (d,) = lago.db.leer("revision_diffs")
    assert (d["artifact_id"], d["previous_artifact_id"], d["rev_from"], d["rev_to"]) == (r["artifact_id"], rev1, "1",
                                                                                          "2")
    claves = {k for k, _ in lago.db.listar("ifc")}
    assert d["diff_ifc_uri"] in claves and d["bcf_uri"] in {k for k, _ in lago.db.listar("reports")}
    assert {(m["rev"], m["snapshot_id"]) for m in lago.db.leer("ifc_models")} == {("1", VE), ("2", "ve-V101-r2")}


def test_rev1_y_rev2_a_la_vez_compilan_en_orden(lago):
    lago.alex(4850.0, ve="ve-V101-r2", rev=2, when=at(0))     # la rev2 se escribe antes
    lago.alex(4800.0, when=at(1))
    assert [o["json_id"] for o in pendientes(lago.db, engine_version=EV)] == [VE, "ve-V101-r2"]
    res = lago.run()
    r1, r2 = res["resultados"]
    assert (r1["json_id"], r1["diff_id"]) == (VE, None)
    assert r2["json_id"] == "ve-V101-r2" and r2["diff_id"] is not None
    assert lago.db.leer("revision_diffs")[0]["previous_artifact_id"] == r1["artifact_id"]


def test_las_ordenes_van_por_equipo_y_revision():
    filas = [("b2", "B", 2, at(1)), ("a1", "A", 1, at(0)), ("b1", "B", 1, at(2)), ("a2", "A", 2, at(0)),
             ("c1", "C", 1, at(5))]
    ords = [{"json_id": j, "tag": t, "rev": r, "written_at": w} for j, t, r, w in filas]
    # A tiene la orden más antigua; dentro de cada equipo, de la revisión más baja a la más alta
    assert [o["json_id"] for o in ordenar(ords)] == ["a1", "a2", "b1", "b2", "c1"]


def test_si_falla_al_guardar_queda_pendiente_y_la_siguiente_pasada_lo_hace(lago, monkeypatch):
    lago.alex(4800.0)

    def storage_caido(*_a, **_k):
        raise OSError("Storage no disponible")

    monkeypatch.setattr(P, "guardar_compilacion", storage_caido)
    (r,) = lago.run()["resultados"]
    assert (r["status"], r["error_type"]) == ("FAILED", "TRANSIENT")
    assert lago.db.leer("ifc_artifacts") == [] and len(pendientes(lago.db, engine_version=EV)) == 1
    monkeypatch.undo()
    assert lago.run()["conteo"] == {"SUCCEEDED": 1}


def test_un_artefacto_sin_validar_sigue_pendiente(lago, monkeypatch):
    """Si se cae entre guardar la compilación y guardar la validación, la versión no se da por compilada."""
    lago.alex(4800.0)

    def validacion_caida(*_a, **_k):
        raise OSError("caída")

    monkeypatch.setattr(P, "guardar_validacion", validacion_caida)
    lago.run(publicar=False)
    assert lago.artefacto(VE)["schema_valid"] is None
    assert [o["json_id"] for o in pendientes(lago.db, engine_version=EV)] == [VE]


def test_solo_una_version(lago):
    lago.alex(4800.0)
    lago.chatbot("M1", None, 4850.0, at(1))
    res = lago.run(json_id="M1", publicar=False)
    assert [r["json_id"] for r in res["resultados"]] == ["M1"]
    assert [o["json_id"] for o in pendientes(lago.db, engine_version=EV)] == [VE]


def test_un_motor_nuevo_recompila_y_el_viejo_no(lago):
    lago.alex(4800.0)
    lago.run()
    assert lago.run(engine_version="motor-nuevo", publicar=False)["ordenes"] == 1
    assert lago.run()["ordenes"] == 0
    assert lago.run(todas=True, publicar=False)["ordenes"] == 1
    assert {a["compiler_version"] for a in lago.db.leer("ifc_artifacts")} == {EV, "motor-nuevo"}


@pytest.mark.parametrize("estado", ["REJECTED", "SUPERSEDED"])
def test_un_json_original_invalidado_no_se_compila_ni_sus_modificaciones(lago, estado):
    lago.alex(4800.0, status=estado)
    lago.chatbot("M1", None, 4850.0, at(1))
    assert pendientes(lago.db, engine_version=EV) == []


def test_nueva_orden_exige_coherencia_entre_tabla_e_id():
    base = {"validated_extraction_id": "V", "json_sha256": "h"}
    with pytest.raises(ValueError):
        nueva_orden({**base, "source_table": "MODIFIED"}, engine_version=EV)
    with pytest.raises(ValueError):
        nueva_orden({**base, "source_table": "VALIDATED", "modification_id": "M"}, engine_version=EV)
    with pytest.raises(ValueError):
        nueva_orden({**base, "source_table": "OTRA"}, engine_version=EV)
    a = nueva_orden({**base, "source_table": "VALIDATED"}, engine_version=EV)
    assert a == nueva_orden({**base, "source_table": "VALIDATED"}, engine_version=EV)
    assert a["ifc_job_id"] != nueva_orden({**base, "source_table": "VALIDATED"}, engine_version="otro")["ifc_job_id"]


def test_cli(lago, capsys, monkeypatch):
    monkeypatch.setattr(ifc_cli, "engine_version", lambda label=None: EV)
    lago.alex(4800.0)
    assert ifc_cli.main(["ordenes"], db=lago.db) == 0
    assert "1 órdenes" in capsys.readouterr().out
    assert ifc_cli.main(["run", "--sin-campos"], db=lago.db) == 0
    assert ifc_cli.main(["status"], db=lago.db) == 0
    assert "publicados en ifc_models: 1" in capsys.readouterr().out
    assert ifc_cli.main(["publicar"], db=lago.db) == 0
    assert "Publicados: 1 de 1" in capsys.readouterr().out


def test_una_referencia_nueva_vuelve_a_validar(lago, tmp_path):
    """Validado sin IFC de referencia (G11 SKIPPED); al llegar la referencia, la versión vuelve a estar pendiente y G11
    la compara con ella. Después, nada pendiente."""
    lago.alex(4800.0)
    lago.run()
    art = lago.artefacto(VE)
    (g11,) = lago.db.leer("reference_comparisons", igual={"artifact_id": art["artifact_id"]})
    assert g11["status"] == "SKIPPED_REFERENCE_UNAVAILABLE" and g11["reference_uri"] is None
    assert pendientes(lago.db, engine_version=EV) == []

    clave = "uploads/V-101/V-101.ifc"
    lago.db.subir("documents", clave, lago.db.bajar("ifc", art["uri"]))
    lago.db.guardar("documents", [{"doc_id": "ref-v101", "tag": "V-101", "equipment_id": "EQ-V101",
                                   "doc_type": "REFERENCE_MODEL", "file_ext": "ifc", "storage_path": clave,
                                   "is_latest": True}], "doc_id")
    assert [o["json_id"] for o in pendientes(lago.db, engine_version=EV)] == [VE]
    assert lago.run()["conteo"] == {"SUCCEEDED": 1}
    usadas = {r["reference_uri"] for r in lago.db.leer("reference_comparisons")
              if r["artifact_id"] in {a["artifact_id"] for a in lago.db.leer("ifc_artifacts")
                                      if a["snapshot_id"] == VE}}
    assert clave in usadas
    assert pendientes(lago.db, engine_version=EV) == []

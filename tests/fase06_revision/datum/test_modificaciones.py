"""Modificaciones de Datum (``datum.modificaciones``): planificar, aplicar, guardar y quién puede. Sin red y sin gasto.

El modelo es el ejemplo del contrato EJ-V-0001 (capa B, con plataforma después de las boquillas). Los de los
planificadores vienen de ``chatbot/tests/test_chatbot.py`` de hack-tc03; los demás son nuevos.
"""

from __future__ import annotations

import asyncio
import copy
import datetime as dt
import json
from pathlib import Path

import pytest

from vellum.core.almacen import AlmacenLocal
from vellum.core.contrato import capas
from vellum.core.contrato.capas.desglose import extracted_fields_row
from vellum.fase06_revision.datum import Sesiones, publicar, turno
from vellum.fase06_revision.datum.catalogo import Contexto, leer
from vellum.fase06_revision.datum.consulta import Consultor, DatosAlmacen
from vellum.fase06_revision.datum.modificaciones import apply_plan, plan_edits, versiones
from vellum.fase06_revision.datum.modificaciones.herramientas import aplicar, planes_en, planificar, ver_versiones

EJEMPLOS = Path(__file__).resolve().parents[3] / "contracts" / "ejemplos"
MODELO = json.loads((EJEMPLOS / "EJ-V-0001_rev1.modelo.json").read_text(encoding="utf-8"))
LECTURAS = json.loads((EJEMPLOS / "EJ-V-0001_rev1.lecturas.json").read_text(encoding="utf-8"))
TAG, EQ, VE = "EJ-V-0001", "e-EJV", "ve-EJV-1"
ADMIN, ANA, BEA, DANI, EVA = (f"00000000-0000-0000-0000-0000000000{x}" for x in ("01", "0a", "0b", "0d", "0e"))
AHORA = dt.datetime(2026, 11, 29, 12, 0, tzinfo=dt.UTC)


def _base(payload=None) -> dict:
    return {"validated_extraction_id": VE, "modification_id": None, "equipment_id": EQ, "tag": TAG, "rev": 1,
            "payload": payload or MODELO}


def _aplicar(instruccion: str, payload=None):
    plan = plan_edits(payload or MODELO, instruccion)
    assert not plan.needs_clarification, plan.clarification
    return apply_plan(_base(payload), plan, modified_by="ana@x.es", now=AHORA)


def _param(payload, cid, nombre):
    return next(c for c in payload["components"] if c["id"] == cid)["params"][nombre]


def poblar(db) -> None:
    """El equipo con su JSON crudo, su versión 0 y el catálogo; lo común al almacén local y a Postgres."""
    db.guardar("equipment", [{"equipment_id": EQ, "tag": TAG, "profile_id": "STATIC_VESSEL"}], "equipment_id")
    db.guardar("extractions", [{"extraction_id": "ex-EJV-1", "equipment_id": EQ, "tag": TAG, "rev": 1,
                                "profile_id": "STATIC_VESSEL", "payload": LECTURAS, "status": "INFERRED"}],
               "extraction_id")
    db.guardar("validated_extractions", [{
        "validated_extraction_id": VE, "extraction_id": "ex-EJV-1", "equipment_id": EQ, "tag": TAG, "rev": 1,
        "profile_id": "STATIC_VESSEL", "payload": MODELO, "json_sha256": capas.model_sha256(MODELO),
        "status": "VALIDATED", "created_at": "2026-11-28T10:00:00+00:00"}], "validated_extraction_id")


@pytest.fixture
def db(tmp_path):
    """Almacén local con el equipo, su extracted_fields, el catálogo y usuarios: ana dueña del plano, bea con
    lectura, dani con escritura, eva sin nada y un ADMIN."""
    db = AlmacenLocal(tmp_path / "almacen")
    poblar(db)
    db.guardar("extracted_fields", [extracted_fields_row(
        MODELO, LECTURAS, json_id=VE, source_table="VALIDATED", validated_extraction_id=VE, equipment_id=EQ,
        created_at="2026-11-28T10:00:00+00:00")], "json_id")
    db.guardar("app_users", [{"user_id": u, "email": e, "role": r, "active": True} for u, e, r in (
        (ADMIN, "admin@x.es", "ADMIN"), (ANA, "ana@x.es", "USER"), (BEA, "bea@x.es", "USER"),
        (DANI, "dani@x.es", "USER"), (EVA, "eva@x.es", "USER"))], "user_id")
    db.guardar("plan_acl", [{"doc_family_id": "f-EJV-GA", "equipment_id": EQ, "visibility": "PRIVATE",
                             "owner_id": ANA}], "doc_family_id")
    db.guardar("plan_members", [{"doc_family_id": "f-EJV-GA", "user_id": BEA, "access": "READ"},
                                {"doc_family_id": "f-EJV-GA", "user_id": DANI, "access": "WRITE"}],
               ["doc_family_id", "user_id"])
    publicar(db)
    return db


def _ctx(db, user_id=None, permitidos=(), planes=None) -> Contexto:
    return Contexto(session_id="s1", usuario="ana@x.es", consultor=Consultor(DatosAlmacen(db)), db=db,
                    user_id=user_id, modelo="claude-haiku-5-5", permitidos=set(permitidos), planes=planes or {})


# ------------------------------------------------------------------ planificador (de hack-tc03)

def test_anadir_boquilla_con_angulo_sin_la_palabra_orientacion():
    plan = plan_edits(MODELO, "Añade una boquilla N9 de 4 pulgadas a 90 grados")
    (op,) = plan.ops
    assert (op.op, op.target, op.params["size"], op.params["orientation"]) == ("ADD", "NOZZLE:N9", 4.0, 90.0)


def test_relativo_absoluto_compuesto_y_unidades():
    plan = plan_edits(MODELO, "Sube la boquilla N1 200 mm y cambia la orientación de N2 a 180 grados; baja N3 5 cm")
    s = {n: _param(MODELO, f"NOZZLE:{n}", "s")["v"] for n in ("N1", "N3")}
    assert [(o.target, o.value) for o in plan.ops] == [("NOZZLE:N1.elevation", s["N1"] + 200),
                                                       ("NOZZLE:N2.orientation", 180.0),
                                                       ("NOZZLE:N3.elevation", s["N3"] - 50)]


def test_boquilla_que_no_existe_pide_aclaracion_y_valores_imposibles_se_rechazan():
    plan = plan_edits(MODELO, "Cambia la orientación de N7 a 90 grados")
    assert plan.needs_clarification and "N7" in plan.clarification
    for imposible in ("Cambia la proyección de N1 a -5 mm", "Cambia N3 a rating 333#"):
        with pytest.raises(ValueError):
            _aplicar(imposible)


# ------------------------------------------------------------------ aplicador: la versión cumple el contrato

def test_cambiar_un_parametro_deja_el_del_ingeniero_el_anterior_en_alt_y_quita_su_aviso():
    v = _aplicar("Cambia la orientación de N3 a 265 grados")
    th = _param(v.payload, "NOZZLE:N3", "theta")
    assert th["v"] == 265.0 and th["b"] == "HUMAN" and th["src"][0].startswith("chg:") and "u" not in th
    assert th["alt"][0]["v"] == 270.0
    assert not any(i["component"] == "NOZZLE:N3" and i["param"] == "theta" for i in v.payload["issues"])
    assert not capas.validate_model(v.payload) and v.json_sha256 == capas.model_sha256(v.payload)
    assert MODELO == json.loads((EJEMPLOS / "EJ-V-0001_rev1.modelo.json").read_text())        # la base intacta


def test_tl_tl_mueve_la_tangente_del_fondo_y_la_temperatura_va_en_degc():
    v = _aplicar("Cambia la longitud entre tangentes a 9000 mm")
    assert _param(v.payload, "HEAD:TOP", "s_tangent")["v"] == _param(v.payload, "SHELL:1", "s1")["v"]
    t = _aplicar("Pon la temperatura de diseño a 200 °C").payload["attributes"]["design"]["design_temperature"]
    assert (t["v"], t["u"], t["raw"]) == (200.0, "degC", "200 degC")


def test_cambiar_el_tamano_recalcula_lo_de_norma_y_no_toca_lo_leido():
    v = _aplicar("Cambia N2 a 6 pulgadas")
    p = next(c for c in v.payload["components"] if c["id"] == "NOZZLE:N2")["params"]
    assert (p["dn"]["v"], p["neck_outer_diameter"]["v"], p["neck_thickness"]["v"]) == (150.0, 168.3, 11.0)
    assert p["neck_thickness"]["src"] == ["NOZZLE:N2.nps", "NOZZLE:N2.schedule"]          # su schedule 80 leído
    assert {c["field_name"] for c in v.changes} == {"nps", "dn", "neck_outer_diameter", "neck_thickness",
                                                    "flange_outer_diameter", "flange_thickness"}
    leido = copy.deepcopy(MODELO)
    _param(leido, "NOZZLE:N2", "flange_outer_diameter").update(b="READ", src=["r:025"])
    _param(leido, "NOZZLE:N2", "flange_outer_diameter").pop("rule")
    v = _aplicar("Cambia N2 a 6 pulgadas", leido)
    assert _param(v.payload, "NOZZLE:N2", "flange_outer_diameter")["v"] == 254.0            # el leído se queda


def test_boquilla_nueva_completa_por_defecto_con_aviso_y_en_su_sitio():
    v = _aplicar("Añade una boquilla N9 de 4 pulgadas a 90 grados")
    ids = [c["id"] for c in v.payload["components"]]
    assert ids.index("NOZZLE:N9") == ids.index("NOZZLE:N4") + 1 < ids.index("PLATFORM:P1")   # orden D8
    n9 = next(c for c in v.payload["components"] if c["id"] == "NOZZLE:N9")
    assert (n9["kind"], n9["mount"], n9["host"]) == ("NOZZLE", "RADIAL", "SHELL:1")
    p = n9["params"]
    assert p["nps"]["b"] == "HUMAN" and p["theta"]["v"] == 90.0 and p["s"]["b"] == "DEFAULT"
    assert (p["dn"]["v"], p["dn"]["rule"], p["flange_outer_diameter"]["rule"]) == (100.0, "STD.NPS_TO_DN@1",
                                                                                   "STD.ASME_B16_5@2020")
    assert {i["param"] for i in v.payload["issues"] if i["component"] == "NOZZLE:N9"} == {
        "rating_class", "flange_type", "facing", "s", "face_distance", "offset"}
    assert not capas.validate_model(v.payload)


def test_borrar_una_boquilla_quita_sus_avisos():
    v = _aplicar("Elimina la boquilla N3")
    assert "NOZZLE:N3" not in [c["id"] for c in v.payload["components"]]
    assert not any(i.get("component") == "NOZZLE:N3" for i in v.payload["issues"])
    assert not capas.validate_model(v.payload)


# ------------------------------------------------------------------ herramientas, permisos y ramas

def test_planificar_aplicar_con_el_boton_y_con_permiso(db):
    plan = planificar({"tag": "ej-v-0001", "instruccion": "Sube la boquilla N1 200 mm"}, _ctx(db), None)
    assert plan["estado"] == "RESUELTO" and plan["tag"] == TAG and plan["n_changes"] == 1
    pid = plan["plan_id"]
    planes = {pid: plan}
    assert aplicar({"plan_id": pid}, _ctx(db, ANA, planes=planes), None)["estado"] == "PENDIENTE_PERMISO"
    assert aplicar({"plan_id": pid}, _ctx(db, None, [pid], planes), None)["motivo"].startswith("Guardar una versión")
    for sin_permiso in (BEA, EVA):
        r = aplicar({"plan_id": pid}, _ctx(db, sin_permiso, [pid], planes), None)
        assert r["estado"] == "ERROR" and "permiso de escritura" in r["motivo"]
    assert db.leer("modified_extractions") == []

    ctx = _ctx(db, ANA, [pid], planes)
    r = aplicar({"plan_id": pid}, ctx, None)
    assert r["estado"] == "RESUELTO" and pid not in ctx.permitidos                     # el permiso vale una vez
    (fila,) = db.leer("modified_extractions")
    assert fila["modification_id"] == r["modification_id"] and fila["json_sha256"] == capas.model_sha256(fila["payload"])
    assert (fila["modified_by"], fila["chatbot_session_id"], fila["chatbot_model"]) == ("ana@x.es", "s1",
                                                                                          "claude-haiku-5-5")
    assert db.leer("validated_extractions", ["status"])[0]["status"] == "MODIFIED"
    assert aplicar({"plan_id": pid}, ctx, None)["estado"] == "PENDIENTE_PERMISO"


def test_dos_ingenieros_sobre_la_misma_base_abren_dos_ramas(db):
    for user, ins in ((DANI, "Sube la boquilla N1 200 mm"), (ADMIN, "Baja la boquilla N1 100 mm")):
        p = planificar({"tag": TAG, "instruccion": ins, "json_id": VE}, _ctx(db), None)
        assert aplicar({"plan_id": p["plan_id"]}, _ctx(db, user, [p["plan_id"]], {p["plan_id"]: p}), None)[
            "estado"] == "RESUELTO"
    vs = ver_versiones({"tag": TAG}, _ctx(db), None)["versiones"]
    assert [(v["source_table"], v["version_no"], v["n_branches"], v["ifc_status"]) for v in vs] == [
        ("VALIDATED", 0, 2, "SIN_COMPILAR"), ("MODIFIED", 1, 2, "SIN_COMPILAR"), ("MODIFIED", 2, 2, "SIN_COMPILAR")]
    # sin json_id, la base es la cabeza más reciente: el tercer cambio sale de la segunda rama
    p = planificar({"tag": TAG, "instruccion": "Gira N2 90 grados"}, _ctx(db), None)
    assert p["base_modification_id"] == vs[2]["modification_id"]


def test_si_los_cambios_ya_no_coinciden_no_se_guarda(db):
    p = planificar({"tag": TAG, "instruccion": "Sube la boquilla N1 200 mm"}, _ctx(db), None)
    p["cambios"][0]["value_after"] = "9999"
    r = aplicar({"plan_id": p["plan_id"]}, _ctx(db, ANA, [p["plan_id"]], {p["plan_id"]: p}), None)
    assert r["estado"] == "ERROR" and db.leer("modified_extractions") == []


def test_planificar_lo_que_no_cumpliria_el_contrato_o_no_entiende(db):
    r = planificar({"tag": TAG, "instruccion": "Cambia N3 a rating 333#"}, _ctx(db), None)
    assert r["estado"] == "ERROR" and "333" in r["motivo"]
    r = planificar({"tag": TAG, "instruccion": "haz algo bonito"}, _ctx(db), None)
    assert r["estado"] == "AMBIGUO" and r["formas_admitidas"]
    assert planificar({"tag": "NO-EXISTE", "instruccion": "x"}, _ctx(db), None)["estado"] == "ERROR"


def test_los_planes_se_recuperan_de_la_conversacion_aunque_lleven_la_guia_detras():
    plan = {"estado": "RESUELTO", "plan_id": "plan-1", "cambios": []}
    historial = [
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "planificar_modificacion",
                                           "input": {}},
                                          {"type": "tool_use", "id": "t2", "name": "consultar_campo", "input": {}}]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1",
             "content": json.dumps(plan) + "\n\n[Skill «modificaciones» activa: …]"},
            {"type": "tool_result", "tool_use_id": "t2", "content": json.dumps({**plan, "plan_id": "falso"})}]},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t3", "name": "planificar_modificacion",
                                           "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t3", "content": '{"estado": "RES'}]},
    ]
    assert planes_en(historial) == {"plan-1": plan}


# ------------------------------------------------------------------ de punta a punta

def test_dos_turnos_planifica_el_boton_y_guarda(db, falso):
    sesiones = Sesiones(db)
    eventos: list[dict] = []

    async def emit(ev):
        eventos.append(ev)

    cliente = falso(
        {"content": [{"type": "tool_use", "id": "toolu_p", "name": "planificar_modificacion",
                      "input": {"tag": TAG, "instruccion": "Sube la boquilla N1 200 mm"}}], "stop": "tool_use"},
        {"content": [{"type": "text", "text": "Pulsa «Aplicar» para guardarlo."}]})
    asyncio.run(turno(db, mensaje="sube la N1 200 mm", usuario="ana@x.es", user_id=ANA, emit=emit, cliente=cliente,
                      sesiones=sesiones))
    permiso = next(e for e in eventos if e["type"] == "permiso")
    sid = next(e["id"] for e in eventos if e["type"] == "session")
    assert permiso["tag"] == TAG and permiso["cambios"][0]["value_after"] == "5000"
    assert db.leer("modified_extractions") == []

    cliente = falso(
        {"content": [{"type": "tool_use", "id": "toolu_a", "name": "aplicar_modificacion",
                      "input": {"plan_id": permiso["plan_id"]}}], "stop": "tool_use"},
        {"content": [{"type": "text", "text": "Guardado."}]})
    asyncio.run(turno(db, mensaje="", usuario="ana@x.es", user_id=ANA, sesion=sid, permitir=permiso["plan_id"],
                      emit=emit, cliente=cliente, sesiones=sesiones))
    assert f"[El usuario ha pulsado «Aplicar» en el plan {permiso['plan_id']}]" in json.dumps(
        cliente.llamadas[0]["messages"][-1], ensure_ascii=False)
    (fila,) = db.leer("modified_extractions")
    assert fila["chatbot_session_id"] == sid and fila["n_changes"] == 1


def test_la_version_de_datum_compila_en_el_tramo_ifc_y_la_consulta_la_ve(db):
    """Datum guarda N1 a 5000 mm → el tramo IFC la compila y desglosa → consultar_campo devuelve 5000."""
    from vellum.core.orquestador.ifc import ejecutar

    p = planificar({"tag": TAG, "instruccion": "Cambia la elevación de N1 a 5000 mm"}, _ctx(db), None)
    mod = aplicar({"plan_id": p["plan_id"]}, _ctx(db, ANA, [p["plan_id"]], {p["plan_id"]: p}), None)[
        "modification_id"]
    res = ejecutar(db, engine_version="motor-prueba", timestamp="2026-11-29T00:00:00", log=lambda _l: None)
    por_version = {r["json_id"]: r for r in res["resultados"]}
    assert por_version[mod]["status"] == "SUCCEEDED", por_version[mod]
    assert any(a["snapshot_id"] == mod for a in db.leer("ifc_artifacts"))
    assert {f["json_id"] for f in db.leer("extracted_fields")} == {VE, mod}
    r = Consultor(DatosAlmacen(db)).consultar_campo("elevación de la N1 de EJ-V-0001 rev 1")
    assert r["estado"] == "RESUELTO" and r["valores"][0]["valor"] == 5000.0
    assert "valor cambiado por un ingeniero" in r["valores"][0]["avisos"]
    vs = ver_versiones({"tag": TAG}, _ctx(db), None)["versiones"]
    assert next(v for v in vs if v["json_id"] == mod)["ifc_status"] in ("VALIDATED", "DRAFT", "REJECTED")


# ------------------------------------------------------------------ almacén local y Postgres

def test_guardar_y_listar_versiones_en_los_dos_almacenes(almacen):
    poblar(almacen)
    nueva = apply_plan(versiones.leer(almacen, VE), plan_edits(MODELO, "Sube la boquilla N1 200 mm"),
                       modified_by="ana@x.es", chatbot_session_id="s1", now=AHORA)
    versiones.guardar(almacen, nueva)
    vs = versiones.listar(almacen, TAG)
    assert [(v["source_table"], v["changed_fields"], v["is_latest"]) for v in vs] == [
        ("VALIDATED", [], False), ("MODIFIED", ["NOZZLE:N1.s"], True)]
    leida = versiones.leer(almacen, VE, nueva.modification_id)
    assert leida["payload"] == nueva.payload and capas.model_sha256(leida["payload"]) == leida["json_sha256"]
    assert versiones.leer(almacen, VE)["status"] == "MODIFIED"

"""La capa de chat de Datum (catálogo, bucle, sesiones, turno y CLI) con un modelo falso: sin red y sin gasto."""

from __future__ import annotations

import asyncio
import pytest

from vellum.core.almacen import AlmacenError, AlmacenLocal
from vellum.fase06_revision.datum import Sesiones, filas_codigo, historial_api, leer, publicar, turno
from vellum.fase06_revision.datum import bucle, cli
from vellum.fase06_revision.datum.catalogo import Contexto
from vellum.fase06_revision.datum.consulta import Consultor, DatosAlmacen
from vellum.fase06_revision.datum.modelo import coste

ANA = "00000000-0000-0000-0000-00000000000a"
BEA = "00000000-0000-0000-0000-00000000000b"
PENSAR = {"type": "thinking", "thinking": "Busco la presión de diseño.", "signature": "firma-1"}
CONSULTA = {"type": "tool_use", "id": "toolu_1", "name": "consultar_campo",
            "input": {"pregunta": "presión de diseño de 30V07 rev 2"}}


def _texto(t: str) -> dict:
    return {"type": "text", "text": t}


def _turno(db, cliente, **kw):
    eventos: list[dict] = []

    async def emit(ev):
        eventos.append(ev)

    r = asyncio.run(turno(db, mensaje=kw.pop("mensaje", "¿presión de diseño de 30V07 rev 2?"), usuario="ana@x.es",
                          emit=emit, cliente=cliente, **kw))
    return r, eventos


# ------------------------------------------------------------------ catálogo

def test_publicar_respeta_lo_apagado_y_desactiva_lo_que_sobra(db_plano):
    db_plano.actualizar("datum_tools", [{"name": "search_skills", "enabled": False}], "name")
    assert publicar(db_plano) == {"nuevas": [], "cambian": [], "desactivar": []}
    assert "search_skills" not in leer(db_plano)._por_nombre                  # sigue apagada
    sin_evidencia = [f for f in filas_codigo() if f.name not in ("ver_evidencia", "evidencia")]
    assert publicar(db_plano, sin_evidencia)["desactivar"] == ["evidencia", "ver_evidencia"]
    cat = leer(db_plano)
    assert "ver_evidencia" not in cat._por_nombre and "evidencia" not in cat.guias


def test_sin_catalogo_publicado_pide_publicar(tmp_path):
    with pytest.raises(AlmacenError, match="datum publicar"):
        leer(AlmacenLocal(tmp_path / "vacio"))


def test_definiciones_en_orden_fijo_y_load_skill_solo_con_las_guias(db_plano):
    defs = leer(db_plano).definiciones()
    assert [d["name"] for d in defs] == ["consultar_campo", "buscar_boquilla_por_servicio", "buscar_en_documento",
                                         "ver_evidencia", "listar_conceptos", "ver_versiones",
                                         "planificar_modificacion", "aplicar_modificacion",
                                         "planificar_alta_documento", "registrar_documento", "crear_html",
                                         "load_skill", "search_skills"]
    load = next(d for d in defs if d["name"] == "load_skill")
    assert load["input_schema"]["properties"]["nombre"]["enum"] == ["boquillas", "comparar_revisiones", "documentos",
                                                                    "evidencia", "ficha_equipo", "modificaciones"]


def test_una_herramienta_usada_sin_su_guia_la_trae_detras(db_plano):
    cat = leer(db_plano)
    ctx = Contexto(session_id=None, usuario="ana", consultor=Consultor(DatosAlmacen(db_plano)))
    res = cat.ejecutar("buscar_boquilla_por_servicio", {"servicio": "alimentación", "tag": "30V07", "rev": 2}, ctx)
    assert res["estado"] == "RESUELTO" and res["_guia"].name == "boquillas" and ctx.guias == {"boquillas"}
    assert "_guia" not in cat.ejecutar("buscar_boquilla_por_servicio", {"servicio": "venteo", "tag": "30V07"}, ctx)
    assert cat.ejecutar("no_existe", {}, ctx)["estado"] == "ERROR"


# ------------------------------------------------------------------ turno y sesiones

def test_turno_consulta_responde_y_guarda_la_conversacion(db_plano, falso):
    cliente = falso({"content": [PENSAR, CONSULTA], "stop": "tool_use"},
                           {"content": [_texto("La presión de diseño es 200 mm.")]})
    r, ev = _turno(db_plano, cliente, user_id=ANA)
    tipos = [e["type"] for e in ev]
    assert tipos[0] == "session" and "thinking_start" in tipos and tipos[-1] == "done"
    res = next(e for e in ev if e["type"] == "tool_result")
    assert res["ok"] and res["summary"].startswith("RESUELTO · presión de diseño 200.0 mm · rev 2")
    assert any(e["type"] == "evidence" and e["page"] == 1 for e in ev)
    assert (r["stop"], r["steps"], r["tokens_in"]) == ("answer", 2, 2000)
    assert r["cost_usd"] == pytest.approx(2 * coste("claude-haiku-5-5", 1000, 200))
    assert cliente.llamadas[0]["model"] == "claude-haiku-5-5"                   # Haiku por defecto
    assert cliente.llamadas[0]["thinking"] == {"type": "adaptive", "display": "summarized"}

    sid = next(e["id"] for e in ev if e["type"] == "session")
    fila = Sesiones(db_plano).abrir(sid, ANA)
    assert [m["role"] for m in fila["messages"]] == ["user", "assistant", "user", "assistant"]
    assert fila["messages"][1]["content"][0] == PENSAR                          # el razonamiento, tal cual
    assert (fila["tokens_in"], fila["tokens_out"], fila["model"]) == (2000, 400, "claude-haiku-5-5")

    # Segundo turno en la misma conversación: el modelo recibe todo lo anterior, limpio, y se añade al final
    cliente2 = falso({"content": [_texto("De nada.")]})
    _turno(db_plano, cliente2, user_id=ANA, sesion=sid, mensaje="gracias")
    enviados = cliente2.llamadas[0]["messages"]
    assert len(enviados) == 5 and enviados[1]["content"][0] == PENSAR
    assert all(set(m) == {"role", "content"} for m in enviados)
    assert len(Sesiones(db_plano).abrir(sid, ANA)["messages"]) == 6


def test_una_conversacion_ajena_no_se_continua_ni_se_lee(db_plano, falso):
    _, ev = _turno(db_plano, falso({"content": [_texto("hola")]}), user_id=ANA)
    sid = next(e["id"] for e in ev if e["type"] == "session")
    with pytest.raises(PermissionError):
        _turno(db_plano, falso(), user_id=BEA, sesion=sid)
    with pytest.raises(PermissionError):
        _turno(db_plano, falso(), sesion=sid)                         # sin usuario tampoco
    assert Sesiones(db_plano).listar(BEA) == []
    lista = Sesiones(db_plano).listar(ANA)
    assert [(s["id"], s["message_count"]) for s in lista] == [(sid, 2)]


def test_sin_usuario_el_turno_no_deja_rastro(db_plano, falso):
    r, ev = _turno(db_plano, falso({"content": [_texto("hola")]}))
    assert r["stop"] == "answer" and not any(e["type"] == "session" for e in ev)
    assert db_plano.leer("datum_sessions") == []


def test_con_un_plano_en_pantalla_entra_la_ficha_de_equipo(db_plano, falso):
    cliente = falso({"content": [_texto("Ficha…")]})
    _, ev = _turno(db_plano, cliente, mensaje="resúmeme este equipo", pantalla={"tag": "30V07", "rev": 2})
    assert {"type": "skill", "name": "ficha_equipo", "reason": "disparador"} in ev
    enviados = cliente.llamadas[0]["messages"]
    assert "[Pantalla] El usuario tiene abierto: plano 30V07, rev 2" in enviados[0]["content"][1]["text"]
    assert enviados[1]["content"][0]["name"] == "load_skill"
    assert enviados[2]["content"][0]["content"].startswith("[Skill «ficha_equipo» activa")


def test_rechazo_del_modelo(db_plano, falso):
    r, ev = _turno(db_plano, falso({"content": [], "stop": "refusal"}))
    assert r["stop"] == "refusal" and any(e.get("delta") == bucle.NOTA_RECHAZO for e in ev)


def test_sin_vueltas_cierra_en_texto_sin_herramientas(db_plano, monkeypatch, falso):
    monkeypatch.setattr(bucle, "MAX_VUELTAS", 1)
    cliente = falso({"content": [CONSULTA], "stop": "tool_use"}, {"content": [_texto("Cierro.")]})
    r, _ = _turno(db_plano, cliente)
    assert r["stop"] == "max_steps" and cliente.llamadas[1]["tool_choice"] == {"type": "none"}


def test_tope_de_contexto_no_llama_al_modelo(db_plano, monkeypatch, falso):
    _, ev = _turno(db_plano, falso({"content": [_texto("hola")]}), user_id=ANA)
    sid = next(e["id"] for e in ev if e["type"] == "session")
    monkeypatch.setattr(bucle, "LIMITE_CONTEXTO", 10)
    cliente = falso()
    r, ev = _turno(db_plano, cliente, user_id=ANA, sesion=sid, mensaje="otra")
    assert r["stop"] == "context_limit" and cliente.llamadas == []
    assert len(Sesiones(db_plano).abrir(sid, ANA)["messages"]) == 2            # no se guarda nada más


def test_historial_api_repara_turnos_cortados_y_limpia_lo_propio():
    raw = [{"role": "user", "content": [_texto("a")], "at": "x"},
           {"role": "assistant", "content": [CONSULTA], "model": "m", "tokens_in": 3},
           {"role": "user", "content": [_texto("b")]},
           {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "huérfano", "content": "x"}]}]
    out = historial_api(raw)
    assert [m["role"] for m in out] == ["user", "assistant", "user", "user"]
    assert out[2]["content"][0] == {"type": "tool_result", "tool_use_id": "toolu_1", "is_error": True,
                                    "content": "sin resultado: el turno se cortó"}
    assert all(set(m) == {"role", "content"} for m in out)


def test_coste_con_el_id_directo_o_el_del_gateway():
    assert coste("anthropic/claude-haiku-5.5", 1_000_000, 0) == coste("claude-haiku-5-5", 1_000_000, 0) == 0.1
    assert coste("anthropic/claude-sonnet-5.5", 0, 1_000_000) == 10.0
    assert coste("modelo-raro", 1_000_000, 0) == 4.0                           # desconocido: la tarifa más cara
    assert coste("claude-haiku-5-5", 0, 0) == 0.0 and coste("claude-haiku-5-5", 1, 0) == 0.000001


# ------------------------------------------------------------------ CLI

def test_cli_publicar_catalogo_y_preguntar(db_plano, monkeypatch, capsys, falso):
    assert cli.main(["publicar", "--ver"], db=db_plano) == 0
    assert "nuevas     —" in capsys.readouterr().out
    assert cli.main(["catalogo"], db=db_plano) == 0
    assert "skill  ficha_equipo" in capsys.readouterr().out
    cliente = falso({"content": [_texto("Son 200 mm.")]})
    monkeypatch.setattr("vellum.core.ia.cliente_async", lambda *a, **k: cliente)
    assert cli.main(["preguntar", "presión de diseño de 30V07", "--email", "ana@x.es"], db=db_plano) == 0
    assert "Son 200 mm." in capsys.readouterr().out
    assert len(Sesiones(db_plano).listar(ANA)) == 1
    assert cli.main(["preguntar", "hola", "--email", "bea@x.es"], db=db_plano) == 1    # bea no está activa
    assert "no es un usuario activo" in capsys.readouterr().err

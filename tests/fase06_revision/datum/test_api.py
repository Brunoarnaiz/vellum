"""La API HTTP de Datum (fase06_revision/api) con un modelo falso y sesiones inventadas: sin red y sin gasto."""

from __future__ import annotations

import base64
import json
import time

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from vellum.fase06_revision.api import auth  # noqa: E402
from vellum.fase06_revision.api.app import Servicios, crear_app  # noqa: E402
from vellum.fase06_revision.api.auth import AuthNoDisponible, NoAutorizado, Usuario, Verificador  # noqa: E402

ANA = "00000000-0000-0000-0000-00000000000a"
BEA = "00000000-0000-0000-0000-00000000000b"
PENSAR = {"type": "thinking", "thinking": "Busco la presión de diseño de 80V01.", "signature": "firma-1"}
CONSULTA = {"type": "tool_use", "id": "toolu_1", "name": "consultar_campo",
            "input": {"pregunta": "presión de diseño de 80V01 rev 2"}}
USUARIOS = {"t-ana": Usuario(ANA, "ana@x.es", {"sub": ANA}), "t-bea": Usuario(BEA, "bea@x.es", {"sub": BEA})}


class _NoCerrar:
    """El almacén del test, con un cerrar() que no hace nada (la API cierra el suyo en cada petición)."""

    def __init__(self, db):
        self._db = db
        self.cerrados = 0

    def __getattr__(self, k):
        return getattr(self._db, k)

    def cerrar(self):
        self.cerrados += 1


def _verificar(token: str) -> Usuario:
    if token == "caido":
        raise AuthNoDisponible("Supabase Auth no contesta")
    if token not in USUARIOS:
        raise NoAutorizado("La sesión no es válida o ha caducado: vuelve a entrar")
    return USUARIOS[token]


@pytest.fixture
def api(db_plano):
    def hacer(cliente=None):
        db = _NoCerrar(db_plano)
        app = crear_app(Servicios(verificar=_verificar, almacenes=lambda u: (db, db), cliente=cliente))
        return TestClient(app), db
    return hacer


def _sse(r) -> list[dict]:
    return [json.loads(linea[6:]) for linea in r.text.split("\n") if linea.startswith("data: ")]


def _cab(token="t-ana"):
    return {"Authorization": f"Bearer {token}"}


def test_salud_y_modelos_sin_sesion(api):
    c, _ = api()
    assert c.get("/api/salud").json() == {"ok": True, "servicio": "datum"}
    m = c.get("/api/chat/modelos").json()
    assert m["default"] == "haiku" and [x["id"] for x in m["modelos"]] == ["opus", "sonnet", "haiku"]


def test_sin_sesion_o_con_una_mala_no_hay_datos(api):
    c, _ = api()
    for ruta in ("/api/chat/tools", "/api/chat/sesiones", "/api/chat/sesiones/x"):
        assert c.get(ruta).status_code == 401
        assert c.get(ruta, headers=_cab("otro")).status_code == 401
    r = c.post("/api/chat", json={"mensaje": "hola"})
    assert r.status_code == 401 and "entra con tu cuenta" in r.json()["detail"]
    assert c.get("/api/chat/tools", headers=_cab("caido")).status_code == 503


def test_catalogo_de_herramientas_y_guias(api):
    c, db = api()
    filas = c.get("/api/chat/tools", headers=_cab()).json()
    nombres = {f["name"]: f for f in filas}
    assert nombres["aplicar_modificacion"]["read_only"] is False
    assert nombres["modificaciones"]["kind"] == "skill" and nombres["consultar_campo"]["kind"] == "tool"
    assert db.cerrados == 2                       # lecturas y escritura, cerradas al terminar


def test_turno_en_streaming_con_razonamiento_herramientas_y_sesion(api, falso):
    cliente = falso({"content": [PENSAR, CONSULTA], "stop": "tool_use"},
                    {"content": [{"type": "text", "text": "La presión de diseño es 200 mm."}]})
    c, db = api(cliente)
    r = c.post("/api/chat", headers=_cab(), json={"mensaje": "¿presión de diseño de 80V01 rev 2?",
                                                  "contexto": {"tag": "80V01", "rev": 2}, "modelo": "claude-haiku-5-5"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    ev = _sse(r)
    tipos = [e["type"] for e in ev]
    assert tipos[0] == "session" and tipos[-1] == "done"
    i = tipos.index
    assert i("thinking_start") < i("thinking") < i("tool") < i("tool_result") < i("text") < i("done")
    assert next(e for e in ev if e["type"] == "thinking")["delta"] == PENSAR["thinking"]
    assert next(e for e in ev if e["type"] == "tool")["args"] == CONSULTA["input"]
    assert next(e for e in ev if e["type"] == "tool_result")["summary"].startswith("RESUELTO · presión de diseño")
    assert any(e["type"] == "evidence" for e in ev)
    assert "[Pantalla] El usuario tiene abierto: plano 80V01, rev 2" in json.dumps(cliente.llamadas[0]["messages"],
                                                                                  ensure_ascii=False)
    assert db.cerrados == 2

    # La conversación queda en la lista de Ana, con el razonamiento guardado para repintarlo
    sid = ev[0]["id"]
    lista = c.get("/api/chat/sesiones", headers=_cab()).json()
    assert [s["id"] for s in lista] == [sid] and lista[0]["message_count"] == 6    # con la guía ficha_equipo
    det = c.get(f"/api/chat/sesiones/{sid}", headers=_cab()).json()
    pensado = next(m for m in det["messages"] if m["role"] == "assistant" and m["content"][0] == PENSAR)
    assert det["id"] == sid and pensado["model"] == "claude-haiku-5-5" and "at" in pensado

    # Bea no la ve, ni la puede continuar
    assert c.get("/api/chat/sesiones", headers=_cab("t-bea")).json() == []
    assert c.get(f"/api/chat/sesiones/{sid}", headers=_cab("t-bea")).status_code == 404
    ev = _sse(c.post("/api/chat", headers=_cab("t-bea"), json={"mensaje": "sigo", "sesion": sid}))
    assert ev == [{"type": "error", "code": "PermissionError", "message": "La conversación no existe o no es tuya"}]


def test_un_fallo_del_turno_llega_como_evento_de_error(api, db_plano):
    db_plano.borrar("datum_tools", todo=True)                # sin catálogo publicado
    c, _ = api()
    ev = _sse(c.post("/api/chat", headers=_cab(), json={"mensaje": "hola"}))
    assert ev[-1]["type"] == "error" and "publícalas" in ev[-1]["message"]


def test_mensaje_vacio_es_422(api):
    c, _ = api()
    assert c.post("/api/chat", headers=_cab(), json={"mensaje": ""}).status_code == 422


# ------------------------------------------------------------------ verificación del JWT

def _jwt(**claims) -> str:
    def b64(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{b64({'alg': 'ES256'})}.{b64(claims)}.firma"


class _Resp:
    def __init__(self, status, datos=None):
        self.status_code, self._datos = status, datos or {}

    def json(self):
        return self._datos


def test_verificador_pregunta_a_auth_y_recuerda_el_token(monkeypatch):
    import requests

    llamadas = []

    def get(url, headers, timeout):
        llamadas.append((url, headers))
        return _Resp(200, {"id": ANA, "email": "ana@x.es"})

    monkeypatch.setattr(requests, "get", get)
    v = Verificador("https://ref.supabase.co/", "sb_publishable_x")
    t = _jwt(sub=ANA, role="authenticated", exp=time.time() + 3600, email="ana@x.es")
    u = v(t)
    assert (u.id, u.email, u.claims["sub"]) == (ANA, "ana@x.es", ANA)
    assert v(t) == u and len(llamadas) == 1                       # la segunda vez, de memoria
    assert llamadas[0][0] == "https://ref.supabase.co/auth/v1/user"
    assert llamadas[0][1] == {"apikey": "sb_publishable_x", "Authorization": f"Bearer {t}"}


def test_verificador_rechaza_caducados_anonimos_y_lo_que_auth_no_acepta(monkeypatch):
    import requests

    respuesta = {"r": _Resp(401)}
    monkeypatch.setattr(requests, "get", lambda url, headers, timeout: respuesta["r"])
    v = Verificador("https://ref.supabase.co", "k")
    with pytest.raises(NoAutorizado, match="caducado"):
        v(_jwt(sub=ANA, role="authenticated", exp=time.time() - 1))
    with pytest.raises(NoAutorizado, match="no es un JWT"):
        v("basura")
    with pytest.raises(NoAutorizado, match="no es válida"):
        v(_jwt(sub=ANA, role="authenticated", exp=time.time() + 60))
    respuesta["r"] = _Resp(200, {"id": ANA})
    with pytest.raises(NoAutorizado, match="usuario con sesión"):
        v(_jwt(sub=ANA, role="anon", exp=time.time() + 60))
    respuesta["r"] = _Resp(500)
    with pytest.raises(AuthNoDisponible):
        v(_jwt(sub=BEA, role="authenticated", exp=time.time() + 60))
    assert auth.claims_de(_jwt(sub=ANA))["sub"] == ANA

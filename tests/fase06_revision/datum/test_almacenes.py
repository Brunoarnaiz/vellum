"""Catálogo y conversaciones de Datum con los dos almacenes: el local y Postgres (uuid, jsonb y text[] de verdad).

La variante de Postgres solo corre con VELLUM_TEST_DATABASE_URL (ver tests/conftest.py).
"""

from __future__ import annotations

import pytest

from vellum.core.almacen import AlmacenLocal
from vellum.fase06_revision.datum import Sesiones, leer, publicar
from vellum.fase06_revision.datum.sesiones import usuario_por_correo


@pytest.fixture
def db(almacen, request):
    almacen.borrar("datum_sessions", todo=True)
    almacen.borrar("datum_tools", todo=True)
    if isinstance(almacen, AlmacenLocal):
        uid = "00000000-0000-0000-0000-00000000000a"
        almacen.guardar("app_users", [{"user_id": uid, "email": "ana@x.es", "active": True}], "user_id")
    else:                                 # auth.users no está en public: el usuario se da de alta como en Supabase
        import psycopg
        with psycopg.connect(request.getfixturevalue("pg_preparada"), autocommit=True) as c:
            c.execute("DELETE FROM public.datum_sessions; DELETE FROM public.app_users; DELETE FROM auth.users")
            c.execute("INSERT INTO auth.users (email) VALUES ('ana@x.es')")        # el trigger de sec crea app_users
    return almacen


def test_publicar_y_leer_el_catalogo(db):
    assert len(publicar(db)["nuevas"]) == 15                                  # 10 herramientas y 5 guías
    assert publicar(db) == {"nuevas": [], "cambian": [], "desactivar": []}       # jsonb y text[] vuelven iguales
    cat = leer(db)
    assert cat.guias["ficha_equipo"].triggers == ["pantalla"]
    assert cat._por_nombre["consultar_campo"].input_schema["required"] == ["pregunta"]


def test_conversacion_crear_anadir_listar_y_abrir(db):
    uid = usuario_por_correo(db, "ana@x.es")
    st = Sesiones(db)
    sid = str(st.crear(uid, "  presión   de diseño  ", "claude-haiku-5-5", tag="80V01")["session_id"])
    st.anadir(sid, uid, [{"role": "user", "content": [{"type": "text", "text": "hola"}]}])
    st.anadir(sid, uid, [{"role": "assistant", "content": [{"type": "text", "text": "hola"}], "model": "m2",
                          "tokens_in": 10, "tokens_out": 5, "cost_usd": 0.000123}])
    fila = st.abrir(sid, uid)
    assert [m["role"] for m in fila["messages"]] == ["user", "assistant"] and fila["messages"][0]["at"]
    assert (fila["tokens_in"], fila["tokens_out"], float(fila["cost_usd"]), fila["model"]) == (10, 5, 0.000123, "m2")
    assert [(s["id"], s["title"], s["message_count"]) for s in st.listar(uid)] == [(sid, "presión de diseño", 2)]
    with pytest.raises(PermissionError):
        st.abrir(sid, "00000000-0000-0000-0000-0000000000ff")

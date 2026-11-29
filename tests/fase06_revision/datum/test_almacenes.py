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
    assert len(publicar(db)["nuevas"]) == 19                                  # 13 herramientas y 6 guías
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


def test_anadir_a_una_conversacion_ajena_no_cambia_nada(db):
    uid = usuario_por_correo(db, "ana@x.es")
    st = Sesiones(db)
    sid = str(st.crear(uid, "hola", "m")["session_id"])
    with pytest.raises(PermissionError):
        st.anadir(sid, "00000000-0000-0000-0000-0000000000ff", [{"role": "user", "content": "intruso"}])
    assert st.abrir(sid, uid)["messages"] == []


def _postgres(db):
    if isinstance(db, AlmacenLocal):
        pytest.skip("solo con Postgres")


def test_dos_procesos_que_anaden_a_la_vez_no_se_pisan(db, request, tmp_path):
    """Lo que pasa con varios procesos de la API: el añadido es un UPDATE con messages || …, no leer y reescribir."""
    from concurrent.futures import ThreadPoolExecutor

    from vellum.core.almacen import AlmacenSupabase

    _postgres(db)
    url = request.getfixturevalue("pg_preparada")
    uid = usuario_por_correo(db, "ana@x.es")
    sid = str(Sesiones(db).crear(uid, "a la vez", "m")["session_id"])

    def trabajador(n: int) -> None:
        mio = AlmacenSupabase(url, None, None, tmp_path / f"c{n}")
        try:
            for i in range(25):
                Sesiones(mio).anadir(sid, uid, [{"role": "user", "content": f"{n}-{i}", "tokens_in": 1,
                                                 "cost_usd": 0.000001}])
        finally:
            mio.cerrar()

    with ThreadPoolExecutor(4) as ex:
        list(ex.map(trabajador, range(4)))
    fila = Sesiones(db).abrir(sid, uid)
    assert len(fila["messages"]) == 100 and fila["tokens_in"] == 100 and float(fila["cost_usd"]) == 0.0001
    assert sorted(m["content"] for m in fila["messages"]) == sorted(f"{n}-{i}" for n in range(4) for i in range(25))


def test_almacen_usuario_lee_con_rls_y_no_escribe(db, request, tmp_path):
    """La API lee como el usuario: sus conversaciones y el catálogo activo, nada más; y no escribe."""
    import psycopg

    from vellum.core.almacen import AlmacenError, AlmacenUsuario

    _postgres(db)
    url = request.getfixturevalue("pg_preparada")
    publicar(db)
    db.actualizar("datum_tools", [{"name": "ver_versiones", "enabled": False}], "name")
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("INSERT INTO auth.users (email) VALUES ('bea@x.es')")
    ana, bea = usuario_por_correo(db, "ana@x.es"), usuario_por_correo(db, "bea@x.es")
    st = Sesiones(db)
    mia = str(st.crear(ana, "mía", "m")["session_id"])
    st.crear(bea, "de bea", "m")

    como_ana = AlmacenUsuario(url, {"sub": ana, "role": "authenticated"}, tmp_path / "c")
    try:
        assert [r["session_id"] for r in como_ana.leer("datum_sessions")] == [mia]
        assert Sesiones(como_ana).listar(ana)[0]["id"] == mia and Sesiones(como_ana).listar(bea) == []
        nombres = {r["name"] for r in como_ana.leer("datum_tools", ["name"])}
        assert "consultar_campo" in nombres and "ver_versiones" not in nombres         # solo el catálogo activo
        assert leer(como_ana)._por_nombre.get("ver_versiones") is None
        assert como_ana.contar("datum_sessions") == 1
        for escribir in (lambda: como_ana.guardar("datum_tools", [], "name"),
                         lambda: Sesiones(como_ana).anadir(mia, ana, [{"role": "user", "content": "x"}])):
            with pytest.raises(AlmacenError, match="no escribe"):
                escribir()
    finally:
        como_ana.cerrar()
    with pytest.raises(AlmacenError, match="claims"):
        AlmacenUsuario(url, {}, tmp_path / "c")


def test_almacen_usuario_aguanta_lecturas_a_la_vez(db, request, tmp_path):
    """Las herramientas de una vuelta leen a la vez en hilos por la misma conexión: no se cruzan las transacciones."""
    from concurrent.futures import ThreadPoolExecutor

    from vellum.core.almacen import AlmacenUsuario

    _postgres(db)
    publicar(db)
    ana = usuario_por_correo(db, "ana@x.es")
    como_ana = AlmacenUsuario(request.getfixturevalue("pg_preparada"), {"sub": ana, "role": "authenticated"},
                              tmp_path / "c")
    try:
        with ThreadPoolExecutor(8) as ex:
            cuentas = list(ex.map(lambda _: len(como_ana.leer("datum_tools", ["name"])), range(64)))
        assert set(cuentas) == {19}
    finally:
        como_ana.cerrar()

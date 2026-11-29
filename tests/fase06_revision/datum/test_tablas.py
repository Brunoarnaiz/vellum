"""Migración datum: forma de datum_tools y datum_sessions y qué ve cada usuario de la web (RLS).

Solo corre con VELLUM_TEST_DATABASE_URL (ver tests/conftest.py): las restricciones y las políticas son de Postgres.
"""

from __future__ import annotations

import json
from contextlib import contextmanager

import pytest

psycopg = pytest.importorskip("psycopg")


@pytest.fixture
def c(pg_preparada):
    c = psycopg.connect(pg_preparada, autocommit=True)
    with c.transaction():
        c.execute("DELETE FROM public.datum_sessions")
        c.execute("DELETE FROM public.datum_tools")
        c.execute("DELETE FROM public.app_users")
        c.execute("DELETE FROM auth.users")
    yield c
    c.close()


@contextmanager
def como(c, user_id=None, rol="authenticated"):
    """Lo que vería la web: rol authenticated (o anon) con el JWT del usuario."""
    with c.transaction(force_rollback=True):
        c.execute(f"SET LOCAL ROLE {rol}")
        if user_id:
            c.execute("SELECT set_config('request.jwt.claims', %s, true)", (json.dumps({"sub": str(user_id)}),))
        yield lambda sql, *a: [r[0] for r in c.execute(sql, a).fetchall()]


def _herramienta(c, name, **extra):
    fila = {"name": name, "kind": "tool", "description": "d", "input_schema": json.dumps({"type": "object"}),
            "target": f"x.{name}", "position": 10} | extra
    cols = ", ".join(fila)
    c.execute(f"INSERT INTO public.datum_tools ({cols}) VALUES ({', '.join(['%s'] * len(fila))})", list(fila.values()))


def test_una_herramienta_lleva_esquema_y_destino_y_una_guia_su_texto(c):
    c.execute("INSERT INTO public.datum_tools (name, kind, description, body, position) "
              "VALUES ('boquillas', 'skill', 'd', '# Boquillas', 100)")
    _herramienta(c, "consultar_campo", skill="boquillas")
    for mala in ({"name": "Mal-Nombre"}, {"kind": "otro"}, {"target": None}, {"body": "no"},
                 {"skill": "no_existe"}):
        with pytest.raises(psycopg.errors.IntegrityError):
            _herramienta(c, mala.pop("name", "x"), **mala)
    with pytest.raises(psycopg.errors.CheckViolation):          # una guía no lleva esquema
        c.execute("INSERT INTO public.datum_tools (name, kind, description, body, input_schema, position) "
                  "VALUES ('g', 'skill', 'd', 'b', '{}', 1)")


def test_la_web_ve_el_catalogo_activo_y_anon_nada(c):
    _herramienta(c, "activa")
    _herramienta(c, "apagada", enabled=False)
    uid = c.execute("INSERT INTO auth.users (email) VALUES ('ana@x.es') RETURNING id").fetchone()[0]
    with como(c, uid) as sel:
        assert sel("SELECT name FROM public.datum_tools ORDER BY 1") == ["activa"]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            sel("UPDATE public.datum_tools SET enabled = true RETURNING name")
    with como(c, rol="anon") as sel, pytest.raises(psycopg.errors.InsufficientPrivilege):
        sel("SELECT name FROM public.datum_tools")


def test_cada_uno_ve_solo_sus_conversaciones(c):
    ana, bea = (c.execute("INSERT INTO auth.users (email) VALUES (%s) RETURNING id", (f"{n}@x.es",)).fetchone()[0]
                for n in ("ana", "bea"))
    for uid, titulo in ((ana, "de ana"), (bea, "de bea")):
        c.execute("INSERT INTO public.datum_sessions (user_id, title, messages) VALUES (%s, %s, %s)",
                  (uid, titulo, json.dumps([{"role": "user", "content": [{"type": "text", "text": "hola"}]}])))
    with como(c, ana) as sel:
        assert sel("SELECT title FROM public.datum_sessions") == ["de ana"]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            sel("INSERT INTO public.datum_sessions (user_id) VALUES (%s) RETURNING 1", ana)
    with como(c, rol="anon") as sel, pytest.raises(psycopg.errors.InsufficientPrivilege):
        sel("SELECT title FROM public.datum_sessions")
    with pytest.raises(psycopg.errors.CheckViolation):          # messages siempre es una lista
        c.execute("INSERT INTO public.datum_sessions (user_id, messages) VALUES (%s, '{}')", (ana,))
    c.execute("DELETE FROM auth.users WHERE id = %s", (bea,))   # borrar el usuario borra sus conversaciones
    assert c.execute("SELECT count(*) FROM public.datum_sessions").fetchone()[0] == 1

"""Migración sec: qué ve cada usuario de la web (rol authenticated con su JWT) por las políticas RLS.

Solo corre con VELLUM_TEST_DATABASE_URL (ver tests/conftest.py): las políticas son de Postgres.
"""

from __future__ import annotations

import json
from contextlib import contextmanager

import pytest

psycopg = pytest.importorskip("psycopg")


@pytest.fixture
def base(pg_preparada):
    """Tres usuarios (admin, ana, bea), dos equipos y cuatro planos:

        X-1 · GA   EXAMPLE (carga del reto), con dos revisiones
        X-1 · HDM  PRIVATE de ana
        Y-2 · GA   PRIVATE de ana, compartido con bea (READ)
        Z-3 · GA   PRIVATE sin dueño (solo ADMIN)
    """
    c = psycopg.connect(pg_preparada, autocommit=True)
    with c.transaction():
        for t in ("table_cells", "text_spans", "page_tiles", "page_regions", "detected_tables", "classifications",
                  "pages", "documents", "plan_members", "plan_acl", "equipment", "app_users"):
            c.execute(f"DELETE FROM public.{t}")
        c.execute("DELETE FROM storage.objects")
        c.execute("DELETE FROM auth.users")
    ids = {}
    for name in ("admin", "ana", "bea"):
        ids[name] = c.execute("INSERT INTO auth.users (email) VALUES (%s) RETURNING id", (f"{name}@x.es",)).fetchone()[0]
    c.execute("UPDATE public.app_users SET role = 'ADMIN' WHERE email = 'admin@x.es'")
    with c.transaction():
        for e in ("X-1", "Y-2", "Z-3"):
            c.execute("INSERT INTO public.equipment (equipment_id, tag) VALUES (%s, %s)", (f"e{e}", e))
        acl = [("fX-GA", "eX-1", "EXAMPLE", None), ("fX-HDM", "eX-1", "PRIVATE", ids["ana"]),
               ("fY-GA", "eY-2", "PRIVATE", ids["ana"]), ("fZ-GA", "eZ-3", "PRIVATE", None)]
        for fam, eq, vis, owner in acl:
            c.execute("INSERT INTO public.plan_acl (doc_family_id, equipment_id, visibility, owner_id) "
                      "VALUES (%s, %s, %s, %s)", (fam, eq, vis, owner))
        c.execute("INSERT INTO public.plan_members (doc_family_id, user_id, access) VALUES ('fY-GA', %s, 'READ')",
                  (ids["bea"],))
        docs = [("dX1", "fX-GA", "eX-1", "datos_reto/X-1/GAD_X-1_rev1.pdf"),
                ("dX2", "fX-GA", "eX-1", "datos_reto/X-1/GAD_X-1_rev2.pdf"),
                ("dXH", "fX-HDM", "eX-1", "uploads/ana/HDM_X-1.pdf"),
                ("dY1", "fY-GA", "eY-2", "uploads/ana/GAD_Y-2.pdf"),
                ("dZ1", "fZ-GA", "eZ-3", "uploads/GAD_Z-3.pdf")]
        for doc, fam, eq, path in docs:
            c.execute("INSERT INTO public.documents (doc_id, doc_family_id, equipment_id, storage_path) "
                      "VALUES (%s, %s, %s, %s)", (doc, fam, eq, path))
            c.execute("INSERT INTO public.pages (page_id, doc_id) VALUES (%s, %s)", (f"{doc}_p1", doc))
            c.execute("INSERT INTO public.text_spans (span_id, page_id, doc_id) VALUES (%s, %s, %s)",
                      (f"{doc}_s1", f"{doc}_p1", doc))
            c.execute("INSERT INTO storage.objects (bucket_id, name) VALUES ('documents', %s), ('pages', %s)",
                      (path, f"v1/{doc}/p001_overview.png"))
        c.execute("INSERT INTO public.classifications (classification_id, doc_id, equipment_id) VALUES "
                  "('cX-doc', 'dX1', 'eX-1'), ('cZ-eq', NULL, 'eZ-3'), ('cY-eq', NULL, 'eY-2')")
    yield c, ids
    c.close()


@contextmanager
def como(c, user_id=None, rol="authenticated"):
    """Lo que vería la web: rol authenticated (o anon) con el JWT del usuario."""
    with c.transaction(force_rollback=True):
        c.execute(f"SET LOCAL ROLE {rol}")
        if user_id:
            c.execute("SELECT set_config('request.jwt.claims', %s, true)", (json.dumps({"sub": str(user_id)}),))
        yield lambda sql, *a: [r[0] for r in c.execute(sql, a).fetchall()]


def test_el_alta_en_auth_crea_el_perfil_user(base):
    c, ids = base
    roles = dict(c.execute("SELECT email, role FROM public.app_users").fetchall())
    assert roles == {"admin@x.es": "ADMIN", "ana@x.es": "USER", "bea@x.es": "USER"}


def test_cada_uno_ve_sus_planos(base):
    c, ids = base
    q = "SELECT doc_id FROM public.documents ORDER BY 1"
    with como(c, ids["admin"]) as sel:
        assert sel(q) == ["dX1", "dX2", "dXH", "dY1", "dZ1"]
    with como(c, ids["ana"]) as sel:
        assert sel(q) == ["dX1", "dX2", "dXH", "dY1"]          # ejemplo + los suyos
    with como(c, ids["bea"]) as sel:
        assert sel(q) == ["dX1", "dX2", "dY1"]                 # ejemplo + el compartido; no la HDM privada de ana


def test_las_revisiones_de_un_plano_van_juntas(base):
    c, ids = base
    with como(c, ids["bea"]) as sel:
        assert sel("SELECT doc_id FROM public.documents WHERE doc_family_id = 'fX-GA' ORDER BY 1") == ["dX1", "dX2"]


def test_lo_derivado_hereda_del_documento(base):
    c, ids = base
    with como(c, ids["bea"]) as sel:
        assert sel("SELECT doc_id FROM public.pages ORDER BY 1") == ["dX1", "dX2", "dY1"]
        assert sel("SELECT doc_id FROM public.text_spans ORDER BY 1") == ["dX1", "dX2", "dY1"]


def test_equipos_y_propuestas(base):
    c, ids = base
    with como(c, ids["bea"]) as sel:
        assert sel("SELECT tag FROM public.equipment ORDER BY 1") == ["X-1", "Y-2"]
        assert sel("SELECT classification_id FROM public.classifications ORDER BY 1") == ["cX-doc", "cY-eq"]
    with como(c, ids["admin"]) as sel:
        assert sel("SELECT tag FROM public.equipment ORDER BY 1") == ["X-1", "Y-2", "Z-3"]


def test_ficheros_de_storage(base):
    c, ids = base
    with como(c, ids["bea"]) as sel:
        names = sel("SELECT name FROM storage.objects ORDER BY 1")
    assert "datos_reto/X-1/GAD_X-1_rev1.pdf" in names and "v1/dY1/p001_overview.png" in names
    assert "uploads/ana/HDM_X-1.pdf" not in names and "v1/dZ1/p001_overview.png" not in names


def test_escribir_en_un_plano(base):
    c, ids = base
    q = "SELECT sec.puede_escribir_plan(%s)"
    with como(c, ids["ana"]) as sel:
        assert sel(q, "fY-GA") == [True] and sel(q, "fX-GA") == [False]      # un ejemplo solo lo escribe un ADMIN
    with como(c, ids["bea"]) as sel:
        assert sel(q, "fY-GA") == [False]                                      # compartido para leer
    c.execute("UPDATE public.plan_members SET access = 'WRITE' WHERE user_id = %s", (ids["bea"],))
    with como(c, ids["bea"]) as sel:
        assert sel(q, "fY-GA") == [True]
    with como(c, ids["admin"]) as sel:
        assert sel(q, "fX-GA") == [True]


def test_perfiles_y_miembros(base):
    c, ids = base
    with como(c, ids["bea"]) as sel:
        assert sel("SELECT email FROM public.app_users") == ["bea@x.es"]
        assert sel("SELECT doc_family_id FROM public.plan_members") == ["fY-GA"]
        assert sel("SELECT doc_family_id FROM public.plan_acl ORDER BY 1") == ["fX-GA", "fY-GA"]
    with como(c, ids["admin"]) as sel:
        assert len(sel("SELECT email FROM public.app_users")) == 3


def test_sin_sesion_no_se_ve_nada(base):
    c, ids = base
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with como(c, rol="anon") as sel:
            sel("SELECT doc_id FROM public.documents")
    with como(c) as sel:                                # authenticated sin usuario: solo los de ejemplo
        assert sel("SELECT doc_id FROM public.documents ORDER BY 1") == ["dX1", "dX2"]


def test_la_web_no_escribe(base):
    c, ids = base
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with como(c, ids["admin"]) as sel:
            sel("UPDATE public.plan_acl SET visibility = 'EXAMPLE' RETURNING doc_family_id")


def test_un_documento_necesita_la_fila_de_su_plano(base):
    c, ids = base
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with c.transaction():
            c.execute("INSERT INTO public.documents (doc_id, doc_family_id) VALUES ('huérfano', 'f-sin-acl')")

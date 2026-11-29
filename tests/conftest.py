"""Configuración común de pytest. Cada carpeta replica la de ``src/vellum``.

Los tests que tocan Postgres solo corren con VELLUM_TEST_DATABASE_URL apuntando a una base desechable: se borra su
esquema public y se aplican las migraciones de supabase/migrations. Nunca la del proyecto de Supabase. Por ejemplo:

    docker run -d --rm --name vellum-pg -e POSTGRES_PASSWORD=vellum -p 127.0.0.1:55432:5432 postgres:17-alpine
    VELLUM_TEST_DATABASE_URL=postgresql://postgres:vellum@127.0.0.1:55432/postgres .venv/bin/python -m pytest
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from vellum.core.almacen import AlmacenLocal, AlmacenSupabase
from vellum.core.almacen.esquema import carpeta_migraciones

PG_URL = os.environ.get("VELLUM_TEST_DATABASE_URL")
# En el orden en que se pueden borrar (las claves foráneas mandan): primero lo que escribe el tramo IFC (fases 04–06),
# después lo de las fases 03 y 02
TABLAS_DATOS = ["revision_diffs", "reference_comparisons", "ifc_inspections", "ifc_component_map", "ifc_models",
                "ifc_artifacts", "extracted_fields", "review_questions", "modified_extractions", "validated_extractions", "extractions",
                "table_cells", "text_spans", "page_tiles", "page_regions", "detected_tables", "classifications",
                "pages", "documents", "plan_members", "plan_acl", "equipment", "app_users"]


@pytest.fixture(autouse=True)
def _sin_supabase_real(monkeypatch):
    """Ningún test puede hablar con el proyecto de Supabase del .env ni gastar en modelos por accidente."""
    for var in ("DATABASE_URL", "SUPABASE_URL", "SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_ROLE_KEY", "ANTHROPIC_API_KEY",
                "VERCEL_AI_GATEWAY", "AI_GATEWAY_API_KEY", "VELLUM_LLM_HAIKU", "VELLUM_LLM_SONNET", "VELLUM_LLM_MODEL",
                "AZURE_DI_ENDPOINT", "AZURE_DI_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("VELLUM_ALMACEN", "local:/dev/null/sin-almacen")
    import vellum.core.almacen as almacen
    monkeypatch.setattr(almacen, "cargar_env", lambda: None)


SUPABASE_MINIMO = """
CREATE SCHEMA storage;
CREATE TABLE storage.buckets (id text PRIMARY KEY, name text, public boolean);
CREATE TABLE storage.objects (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), bucket_id text, name text);
ALTER TABLE storage.objects ENABLE ROW LEVEL SECURITY;
GRANT USAGE ON SCHEMA storage TO authenticated;
GRANT SELECT ON storage.objects TO authenticated;
CREATE SCHEMA auth;
CREATE TABLE auth.users (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), email text);
GRANT USAGE ON SCHEMA auth TO authenticated, anon;
-- como el de Supabase: el usuario sale del JWT de la petición (request.jwt.claims)
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$
  SELECT nullif(coalesce(current_setting('request.jwt.claim.sub', true),
                         (current_setting('request.jwt.claims', true)::jsonb ->> 'sub')), '')::uuid
$$;
"""


def preparar_postgres(url: str) -> None:
    """Base vacía con lo mínimo de Supabase (roles, auth.users, auth.uid() y Storage) y las migraciones del repo."""
    import psycopg
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public; DROP SCHEMA IF EXISTS storage CASCADE; "
                  "DROP SCHEMA IF EXISTS auth CASCADE; DROP SCHEMA IF EXISTS sec CASCADE; DROP SCHEMA IF EXISTS ops CASCADE")
        for rol in ("anon", "authenticated", "service_role"):
            c.execute(f"DO $$ BEGIN CREATE ROLE {rol} NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$")
        c.execute("GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role")
        c.execute(SUPABASE_MINIMO)
        for sql in sorted(carpeta_migraciones().glob("*.sql")):
            c.execute(sql.read_text())


@pytest.fixture(scope="session")
def pg_preparada():
    if not PG_URL:
        pytest.skip("sin VELLUM_TEST_DATABASE_URL (Postgres desechable)")
    preparar_postgres(PG_URL)
    return PG_URL


class PostgresConStorageLocal(AlmacenSupabase):
    """Tablas en el Postgres de pruebas y ficheros en una carpeta (Postgres no trae la API de Storage)."""

    def __init__(self, url: str, carpeta: Path):
        super().__init__(url, None, None, carpeta / "cache")
        self._st = AlmacenLocal(carpeta / "storage", esquema={})

    def subir(self, *a, **k):
        return self._st.subir(*a, **k)

    def bajar(self, *a, **k):
        return self._st.bajar(*a, **k)

    def listar(self, *a, **k):
        return self._st.listar(*a, **k)

    def borrar_ficheros(self, *a, **k):
        return self._st.borrar_ficheros(*a, **k)


@pytest.fixture(params=["local", "postgres"])
def almacen(request, tmp_path):
    """El mismo test con el almacén local y con Postgres (este, vaciado antes de empezar)."""
    if request.param == "local":
        yield AlmacenLocal(tmp_path / "almacen")
        return
    db = PostgresConStorageLocal(request.getfixturevalue("pg_preparada"), tmp_path)
    with db.transaccion():          # page_regions ↔ detected_tables se apuntan entre sí: se borran juntas
        for t in TABLAS_DATOS:
            db.borrar(t, todo=True)
    yield db
    db.cerrar()

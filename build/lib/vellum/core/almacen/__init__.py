"""Único sitio que habla con Supabase: tablas (Postgres), Storage (PDF, IFC, JSON) y colas.
El resto del código pide y guarda a través de esta capa y no sabe dónde vive el dato.
Tiene una versión en ficheros locales para los tests y para trabajar sin red.

    from vellum.core.almacen import conectar
    db = conectar()                       # VELLUM_ALMACEN o, por defecto, Supabase con las variables del .env
    db = conectar("local:out/almacen")    # ficheros locales

Variables (``.env`` en la raíz del repo; ver ``.env.example``):

    VELLUM_ALMACEN        supabase (por defecto) · local · local:<carpeta>
    DATABASE_URL          Postgres de Supabase (pooler en modo sesión)
    SUPABASE_URL          https://<ref>.supabase.co, para Storage
    SUPABASE_SECRET_KEY   clave secreta (sb_secret_…); sirve también SUPABASE_SERVICE_ROLE_KEY
    VELLUM_CACHE_DIR      copia local de lo que se baja de Storage (por defecto ~/.cache/vellum)
    VELLUM_USUARIO        quién escribe (por defecto, el usuario del sistema)

Sustituye (se reescribe, no se copia) a los accesos a Databricks de hack-tc03: ``ingest/databricks_io.py``,
``extract/databricks_backend.py``, ``extract/local_store.py``, ``extract/local_jobs.py``,
``ga2model/resolve/spark_store.py``, ``dashboard/catalog.py`` y ``chat/conexion.py``. De momento cubre lo que usa la
fase 01; las colas llegan con el orquestador.
"""

from __future__ import annotations

import os
from pathlib import Path

from .base import BUCKETS, Almacen, AlmacenError  # noqa: F401
from .local import AlmacenLocal  # noqa: F401
from .supabase import AlmacenSupabase, AlmacenUsuario  # noqa: F401

LOCAL_POR_DEFECTO = "out/almacen"


def cargar_env() -> None:
    """Lee el .env más cercano (subiendo desde el directorio actual) sin pisar lo que ya esté en el entorno."""
    try:
        from dotenv import find_dotenv, load_dotenv
    except ImportError:
        return
    ruta = find_dotenv(usecwd=True)
    if ruta:
        load_dotenv(ruta, override=False)


def conectar(destino: str | None = None) -> Almacen:
    """El almacén que toca: ``destino`` (o VELLUM_ALMACEN) es «supabase», «local» o «local:<carpeta>»."""
    cargar_env()
    destino = (destino or os.environ.get("VELLUM_ALMACEN") or "supabase").strip()
    if destino == "local" or destino.startswith("local:"):
        return AlmacenLocal(Path(destino.partition(":")[2] or LOCAL_POR_DEFECTO))
    if destino != "supabase":
        raise AlmacenError(f"Almacén desconocido «{destino}»: usa supabase, local o local:<carpeta>")
    clave = os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    faltan = [v for v, ok in (("DATABASE_URL", os.environ.get("DATABASE_URL")),
                              ("SUPABASE_URL", os.environ.get("SUPABASE_URL")),
                              ("SUPABASE_SECRET_KEY", clave)) if not ok]
    if faltan:
        raise AlmacenError(f"Faltan {', '.join(faltan)} para conectar con Supabase: rellénalas en el .env "
                           "(cp .env.example .env) o usa --almacen local para trabajar sin red")
    cache = Path(os.environ.get("VELLUM_CACHE_DIR") or Path.home() / ".cache" / "vellum")
    return AlmacenSupabase(os.environ["DATABASE_URL"], os.environ["SUPABASE_URL"], clave, cache)


def conectar_como(claims: dict) -> AlmacenUsuario:
    """Supabase con los permisos de un usuario (RLS): ``claims`` es el contenido de su JWT, ya verificado."""
    cargar_env()
    if not os.environ.get("DATABASE_URL"):
        raise AlmacenError("Falta DATABASE_URL para leer como el usuario")
    cache = Path(os.environ.get("VELLUM_CACHE_DIR") or Path.home() / ".cache" / "vellum")
    return AlmacenUsuario(os.environ["DATABASE_URL"], claims, cache)

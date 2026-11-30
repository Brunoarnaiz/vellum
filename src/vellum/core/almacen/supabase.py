"""Almacén en Supabase: tablas en Postgres (psycopg) y ficheros en Storage (API REST).

La carga nunca inserta fila a fila: copia las filas con COPY a una tabla temporal con los mismos tipos y desde ahí
hace un INSERT … ON CONFLICT (o un UPDATE … FROM) por tabla. Es lo que en hack-tc03 hacían el Parquet del Volume y el
MERGE de Databricks.

Conexión: DATABASE_URL (pooler en modo sesión de Supabase o conexión directa). Storage: SUPABASE_URL y la clave
secreta SUPABASE_SECRET_KEY (o la antigua SUPABASE_SERVICE_ROLE_KEY). Las dos se saltan RLS: este almacén es solo
para el worker y los scripts, nunca para el navegador.
"""

from __future__ import annotations

import itertools
import json
import mimetypes
import shutil
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

from .base import BUCKETS, Almacen, AlmacenError, claves, comprobar_columnas, json_default, sin_repetir

_RETRY = {429, 500, 502, 503, 504}
_PLACEHOLDER = ".emptyFolderPlaceholder"     # lo deja el panel de Supabase al crear una carpeta


class AlmacenSupabase(Almacen):
    def __init__(self, database_url: str | None, supabase_url: str | None, clave: str | None, cache_dir: Path):
        self._database_url = database_url
        self._storage = supabase_url.rstrip("/") + "/storage/v1" if supabase_url else None
        self._clave = clave
        self.cache_dir = Path(cache_dir)
        self.descripcion = f"Supabase ({supabase_url or 'sin Storage'})"
        self._conn = None
        self._http = None
        self._tipos: dict[str, list[tuple[str, int, str]]] = {}
        self._tmp = itertools.count()

    # ------------------------------------------------------------ conexión

    def _db(self):
        if self._conn is not None and (self._conn.closed or getattr(self._conn, "broken", False)):
            # La red cortó la conexión (p. ej. «SSL error: unexpected eof» en una pasada larga contra el pooler).
            # La operación que estaba en curso ya falló con su error; las siguientes abren una conexión nueva en vez
            # de fallar todas con «the connection is closed».
            self._conn = None
        if self._conn is None:
            if not self._database_url:
                raise AlmacenError("Falta DATABASE_URL (ver .env.example: «Connect» → Session pooler)")
            import psycopg
            from psycopg.rows import dict_row
            # autocommit: cada operación abre su propia transacción (o un savepoint dentro de transaccion()).
            # prepare_threshold=None: sin sentencias preparadas, que el pooler en modo transacción no admite.
            # keepalives: una conexión que pasa minutos esperando (una compilación, una página con OCR) no se cae sola
            self._conn = psycopg.connect(self._database_url, autocommit=True, prepare_threshold=None,
                                         row_factory=dict_row, application_name="vellum",
                                         keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=5)
            # Los uuid (usuarios de Supabase Auth) se leen como texto, igual que el resto de identificadores y que
            # en el almacén local.
            from psycopg.types.string import TextLoader
            self._conn.adapters.register_loader("uuid", TextLoader)
        return self._conn

    def cerrar(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # ------------------------------------------------------------ tablas

    def _columnas_tipo(self, tabla: str) -> list[tuple[str, int, str]]:
        """(columna, oid del tipo, tipo escrito) de public.<tabla>, en orden."""
        if tabla not in self._tipos:
            rows = self._db().execute(
                "SELECT a.attname AS col, a.atttypid::int AS oid, format_type(a.atttypid, a.atttypmod) AS tipo "
                "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relname = %s AND a.attnum > 0 AND NOT a.attisdropped "
                "ORDER BY a.attnum", (tabla,)).fetchall()
            if not rows:
                raise AlmacenError(f"No existe la tabla public.{tabla}: aplica las migraciones (make db-push)")
            self._tipos[tabla] = [(r["col"], r["oid"], r["tipo"]) for r in rows]
        return self._tipos[tabla]

    def columnas(self, tabla: str) -> list[str]:
        return [c for c, _, _ in self._columnas_tipo(tabla)]

    def _where(self, tabla: str, igual: dict | None, en: dict | None):
        from psycopg import sql
        tipos = {c: t for c, _, t in self._columnas_tipo(tabla)}
        partes, params = [], []

        def col(c: str):
            if c not in tipos:
                raise AlmacenError(f"{tabla}: no existe la columna {c}")
            # los uuid se comparan como texto (en el almacén son str)
            return sql.SQL("{}::text").format(sql.Identifier(c)) if tipos[c] == "uuid" else sql.Identifier(c)

        for c, v in (igual or {}).items():
            if v is None:
                partes.append(sql.SQL("{} IS NULL").format(col(c)))
            else:
                partes.append(sql.SQL("{} = %s").format(col(c)))
                params.append(v)
        for c, vs in (en or {}).items():
            partes.append(sql.SQL("{} = ANY(%s)").format(col(c)))
            params.append(list(vs))
        if not partes:
            return sql.SQL(""), params
        return sql.SQL(" WHERE ") + sql.SQL(" AND ").join(partes), params

    def leer(self, tabla, columnas=None, *, igual=None, en=None, orden=None):
        from psycopg import sql
        cols = columnas or self.columnas(tabla)
        where, params = self._where(tabla, igual, en)
        q = sql.SQL("SELECT {} FROM {}").format(sql.SQL(", ").join(map(sql.Identifier, cols)),
                                               sql.Identifier("public", tabla)) + where
        if orden:
            q += sql.SQL(" ORDER BY ") + sql.SQL(", ").join(map(sql.Identifier, orden))
        return self._db().execute(q, params).fetchall()

    def contar(self, tabla, *, igual=None, en=None):
        from psycopg import sql
        where, params = self._where(tabla, igual, en)
        q = sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier("public", tabla)) + where
        return int(self._db().execute(q, params).fetchone()["n"])

    def _cargar_temporal(self, cur, tabla: str, cols: list[str], filas: list[dict]):
        """Copia las filas (solo esas columnas) a una tabla temporal con los tipos de la tabla. Devuelve su nombre."""
        from psycopg import sql
        from psycopg.types.json import Jsonb
        tipos = {c: (oid, t) for c, oid, t in self._columnas_tipo(tabla)}
        tmp = sql.Identifier(f"_vellum_{tabla}_{next(self._tmp)}")
        cur.execute(sql.SQL("CREATE TEMP TABLE {} ({}) ON COMMIT DROP").format(
            tmp, sql.SQL(", ").join(sql.SQL("{} {}").format(sql.Identifier(c), sql.SQL(tipos[c][1])) for c in cols)))
        es_json = [tipos[c][1] in ("jsonb", "json") for c in cols]
        with cur.copy(sql.SQL("COPY {} ({}) FROM STDIN").format(
                tmp, sql.SQL(", ").join(map(sql.Identifier, cols)))) as cp:
            # uuid va como texto (en el almacén los uuid son str): lo interpreta Postgres al copiar
            cp.set_types([25 if tipos[c][1] == "uuid" else tipos[c][0] for c in cols])
            for f in filas:
                cp.write_row([Jsonb(f.get(c), dumps=_dumps) if j and f.get(c) is not None else _python(f.get(c))
                              for c, j in zip(cols, es_json)])
        return tmp

    def guardar(self, tabla, filas, clave, actualizar=None):
        from psycopg import sql
        if not filas:
            return
        conocidas = self.columnas(tabla)
        comprobar_columnas(tabla, filas, conocidas)
        ks = claves(clave)
        # Una carga por cada juego de columnas: una fila que no trae una columna no la pisa con NULL.
        grupos: dict[tuple, list[dict]] = {}
        for f in sin_repetir(filas, ks):
            grupos.setdefault(tuple(c for c in conocidas if c in f), []).append(f)
        with self._db().transaction(), self._db().cursor() as cur:
            for cols, grupo in grupos.items():
                cambiar = [c for c in cols if c not in ks] if actualizar == "*" else \
                    [c for c in (actualizar or []) if c in cols and c not in ks]
                lista = sql.SQL(", ").join(map(sql.Identifier, cols))
                if cambiar:
                    accion = sql.SQL("DO UPDATE SET ") + sql.SQL(", ").join(
                        sql.SQL("{0} = EXCLUDED.{0}").format(sql.Identifier(c)) for c in cambiar)
                else:
                    accion = sql.SQL("DO NOTHING")
                tmp = self._cargar_temporal(cur, tabla, list(cols), grupo)
                cur.execute(sql.SQL("INSERT INTO {} ({}) SELECT {} FROM {} ON CONFLICT ({}) ").format(
                    sql.Identifier("public", tabla), lista, lista, tmp,
                    sql.SQL(", ").join(map(sql.Identifier, ks))) + accion)
                cur.execute(sql.SQL("DROP TABLE {}").format(tmp))

    def actualizar(self, tabla, filas, clave):
        from psycopg import sql
        if not filas:
            return
        conocidas = self.columnas(tabla)
        ks = claves(clave)
        grupos: dict[tuple, list[dict]] = {}
        for f in filas:
            grupos.setdefault(tuple(comprobar_columnas(tabla, [f], conocidas)), []).append(f)
        with self._db().transaction(), self._db().cursor() as cur:
            for cols, grupo in grupos.items():
                cambiar = [c for c in cols if c not in ks]
                if any(k not in cols for k in ks) or not cambiar:
                    raise AlmacenError(f"{tabla}: para actualizar hace falta la clave ({', '.join(ks)}) y alguna "
                                       "columna más")
                tmp = self._cargar_temporal(cur, tabla, list(cols), sin_repetir(grupo, ks))
                cur.execute(sql.SQL("UPDATE {} AS t SET {} FROM {} AS s WHERE {}").format(
                    sql.Identifier("public", tabla),
                    sql.SQL(", ").join(sql.SQL("{0} = s.{0}").format(sql.Identifier(c)) for c in cambiar),
                    tmp, sql.SQL(" AND ").join(sql.SQL("t.{0} = s.{0}").format(sql.Identifier(k)) for k in ks)))
                cur.execute(sql.SQL("DROP TABLE {}").format(tmp))

    def borrar(self, tabla, *, igual=None, en=None, todo=False):
        from psycopg import sql
        if not (igual or en or todo):
            raise AlmacenError(f"Borrar toda la tabla {tabla} pide todo=True")
        where, params = self._where(tabla, igual, en)
        with self._db().transaction():
            cur = self._db().execute(sql.SQL("DELETE FROM {}").format(sql.Identifier("public", tabla)) + where, params)
            return cur.rowcount

    @contextmanager
    def transaccion(self) -> Iterator[None]:
        with self._db().transaction():
            yield

    def anadir(self, tabla, igual, *, listas=None, sumar=None, poner=None):
        from psycopg import sql
        from psycopg.types.json import Jsonb
        listas, sumar, poner = listas or {}, sumar or {}, poner or {}
        comprobar_columnas(tabla, [{**listas, **sumar, **poner}], self.columnas(tabla))
        partes, params = [], []
        for c, v in listas.items():
            partes.append(sql.SQL("{0} = coalesce({0}, '[]'::jsonb) || %s").format(sql.Identifier(c)))
            params.append(Jsonb(list(v), dumps=_dumps))
        for c, v in sumar.items():
            partes.append(sql.SQL("{0} = coalesce({0}, 0) + %s").format(sql.Identifier(c)))
            params.append(v)
        for c, v in poner.items():
            partes.append(sql.SQL("{0} = %s").format(sql.Identifier(c)))
            params.append(Jsonb(v, dumps=_dumps) if isinstance(v, (dict, list)) else _python(v))
        if not partes:
            return 0
        where, wp = self._where(tabla, igual, None)
        q = sql.SQL("UPDATE {} SET {}").format(sql.Identifier("public", tabla), sql.SQL(", ").join(partes)) + where
        return self._db().execute(q, params + wp).rowcount

    # ------------------------------------------------------------ Storage

    def _sesion(self):
        if self._storage is None or not self._clave:
            raise AlmacenError("Faltan SUPABASE_URL y SUPABASE_SECRET_KEY para usar Storage (ver .env.example)")
        if self._http is None:
            import requests
            self._http = requests.Session()
            # Con una clave sb_secret_… el gateway cambia Authorization por el JWT de service_role; con la clave
            # antigua (JWT) se usa tal cual. Las dos van en apikey.
            self._http.headers.update({"apikey": self._clave, "Authorization": f"Bearer {self._clave}"})
        return self._http

    @staticmethod
    def _url_clave(bucket: str, clave: str) -> str:
        if bucket not in BUCKETS:
            raise AlmacenError(f"No existe el bucket {bucket} (hay {', '.join(BUCKETS)})")
        clave = clave.strip("/")
        if not clave:
            raise AlmacenError("Clave vacía")
        return f"{quote(bucket)}/{quote(clave, safe='/')}"

    def _pedir(self, metodo: str, url: str, **kw):
        http = self._sesion()
        for intento in range(5):
            r = http.request(metodo, url, timeout=kw.pop("timeout", 300), **kw)
            if r.status_code not in _RETRY:
                return r
            time.sleep(min(2.0 ** intento, 20.0))
        return r

    def subir(self, bucket, clave, origen, tipo=None):
        tipo = tipo or mimetypes.guess_type(str(origen))[0] or "application/octet-stream"
        data = Path(origen).read_bytes()
        r = self._pedir("POST", f"{self._storage}/object/{self._url_clave(bucket, clave)}", data=data,
                        headers={"Content-Type": tipo, "x-upsert": "true", "cache-control": "3600"})
        if r.status_code >= 300:
            raise AlmacenError(f"Storage no aceptó {bucket}/{clave}: {r.status_code} {r.text[:300]}")

    def firmar_subida(self, bucket, clave):
        if bucket not in BUCKETS:
            raise AlmacenError(f"No existe el bucket {bucket} (hay {', '.join(BUCKETS)})")
        r = self._pedir("POST", f"{self._storage}/object/upload/sign/{self._url_clave(bucket, clave)}",
                        headers={"x-upsert": "true"})
        if r.status_code >= 300:
            raise AlmacenError(f"Storage no firmó la subida a {bucket}/{clave}: {r.status_code} {r.text[:300]}")
        from urllib.parse import parse_qs, urlparse
        token = parse_qs(urlparse(r.json()["url"]).query).get("token", [""])[0]
        if not token:
            raise AlmacenError("Storage firmó la subida sin token")
        return {"path": clave, "token": token}

    def bajar(self, bucket, clave):
        local = self.cache_dir / bucket / clave.strip("/")
        if local.exists():
            return local
        local.parent.mkdir(parents=True, exist_ok=True)
        r = self._pedir("GET", f"{self._storage}/object/{self._url_clave(bucket, clave)}", stream=True)
        if r.status_code >= 300:
            raise AlmacenError(f"No se pudo bajar {bucket}/{clave}: {r.status_code} {r.text[:300]}")
        tmp = local.with_name(local.name + ".part")
        with open(tmp, "wb") as f:
            shutil.copyfileobj(r.raw, f)
        tmp.replace(local)
        return local

    def listar(self, bucket, prefijo=""):
        if bucket not in BUCKETS:
            raise AlmacenError(f"No existe el bucket {bucket} (hay {', '.join(BUCKETS)})")
        out: list[tuple[str, int]] = []
        pendientes = [prefijo.strip("/")]
        while pendientes:
            carpeta = pendientes.pop()
            offset = 0
            while True:
                r = self._pedir("POST", f"{self._storage}/object/list/{quote(bucket)}", json={
                    "prefix": carpeta, "limit": 1000, "offset": offset,
                    "sortBy": {"column": "name", "order": "asc"}})
                if r.status_code >= 300:
                    raise AlmacenError(f"No se pudo listar {bucket}/{carpeta}: {r.status_code} {r.text[:300]}")
                items = r.json()
                for it in items:
                    ruta = f"{carpeta}/{it['name']}" if carpeta else it["name"]
                    if it.get("id") is None:            # carpeta
                        pendientes.append(ruta)
                    elif it["name"] != _PLACEHOLDER:
                        out.append((ruta, int((it.get("metadata") or {}).get("size") or 0)))
                if len(items) < 1000:
                    break
                offset += len(items)
        return sorted(out)

    def borrar_ficheros(self, bucket, prefijo):
        claves = [k for k, _ in self.listar(bucket, prefijo)]
        for i in range(0, len(claves), 1000):
            r = self._pedir("DELETE", f"{self._storage}/object/{quote(bucket)}", json={"prefixes": claves[i:i + 1000]})
            if r.status_code >= 300:
                raise AlmacenError(f"No se pudo borrar en {bucket}/{prefijo}: {r.status_code} {r.text[:300]}")
        return len(claves)


def _dumps(v) -> str:
    return json.dumps(v, default=json_default, ensure_ascii=False)


def _python(v):
    """Escalares de numpy → Python (psycopg no los conoce) y tuplas → listas (arrays de Postgres)."""
    if isinstance(v, tuple):
        return [_python(x) for x in v]
    if isinstance(v, list):
        return [_python(x) for x in v]
    if hasattr(v, "tolist") and getattr(v, "ndim", 0) > 0:      # array de numpy
        return [_python(x) for x in v.tolist()]
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):  # escalar de numpy
        return v.item()
    return v


class AlmacenUsuario(AlmacenSupabase):
    """Lecturas con los permisos de un usuario de Supabase Auth (RLS), como las haría la web con su JWT.

    Cada lectura va en su transacción con ``role = authenticated`` y ``request.jwt.claims`` (lo mismo que hace
    PostgREST), así que ``auth.uid()`` y las políticas de ``sec`` ven a ese usuario. No escribe: lo que guarda un
    servicio en nombre del usuario va por un ``AlmacenSupabase`` normal, después de comprobar sus permisos.
    """

    def __init__(self, database_url: str | None, claims: dict, cache_dir: Path):
        if not (claims or {}).get("sub"):
            raise AlmacenError("Las lecturas como usuario necesitan los claims de su JWT (sub)")
        super().__init__(database_url, None, None, cache_dir)
        self._claims = _dumps(claims)
        self.descripcion = f"Supabase como {claims.get('email') or claims['sub']}"
        # Las herramientas de una vuelta se ejecutan a la vez en hilos y comparten esta conexión: sin el candado, sus
        # transacciones se cruzan (psycopg: OutOfOrderTransactionNesting). Reentrante: transaccion() anida lecturas.
        self._cerrojo = threading.RLock()

    @contextmanager
    def _como(self) -> Iterator[None]:
        with self._cerrojo:
            c = self._db()
            with c.transaction():
                c.execute("SELECT set_config('role', 'authenticated', true), "
                          "set_config('request.jwt.claims', %s, true)", (self._claims,))
                yield

    def leer(self, tabla, columnas=None, *, igual=None, en=None, orden=None):
        with self._como():
            return super().leer(tabla, columnas, igual=igual, en=en, orden=orden)

    def contar(self, tabla, *, igual=None, en=None):
        with self._como():
            return super().contar(tabla, igual=igual, en=en)

    @contextmanager
    def transaccion(self) -> Iterator[None]:
        with self._como():
            yield

    def _solo_lectura(self, *_a, **_kw):
        raise AlmacenError("Este almacén lee como el usuario (RLS) y no escribe")

    guardar = actualizar = borrar = anadir = _solo_lectura
    subir = borrar_ficheros = _solo_lectura

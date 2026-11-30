"""Lo que cualquier almacén sabe hacer: tablas (leer, guardar, actualizar, borrar, en transacción) y ficheros.

Las tablas son las de ``supabase/migrations`` (todas en ``public``); las filas van y vienen como ``dict``. Las
cajas y demás columnas ``jsonb`` son ``dict`` o ``list``; las ``text[]`` e ``integer[]``, listas.
Los ficheros viven en buckets (``documents``, ``pages``…) y se nombran por su clave dentro del bucket, que es lo que
guardan las columnas ``*_path`` (``documents.storage_path``, ``pages.overview_path``…).
"""

from __future__ import annotations

import getpass
import os
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

BUCKETS = ("documents", "pages", "extractions", "ifc", "reports", "datum")


class AlmacenError(Exception):
    """Fallo de configuración o de datos que se le explica al usuario tal cual (sin traza)."""


class Almacen(ABC):
    """Interfaz común de ``AlmacenSupabase`` y ``AlmacenLocal``.

    Filtros de lectura, cuenta y borrado: ``igual={"col": valor}`` (``None`` es ``IS NULL``) y
    ``en={"col": [valores]}``; se combinan con AND. Una lista vacía en ``en`` no casa con nada.
    """

    descripcion = "almacén"

    # ------------------------------------------------------------ tablas

    @abstractmethod
    def columnas(self, tabla: str) -> list[str]:
        """Columnas de la tabla, en su orden. AlmacenError si la tabla no existe."""

    @abstractmethod
    def leer(self, tabla: str, columnas: list[str] | None = None, *, igual: dict | None = None,
             en: dict[str, Iterable] | None = None, orden: list[str] | None = None) -> list[dict]:
        """Filas de la tabla que cumplen los filtros (todas las columnas si ``columnas`` es None)."""

    @abstractmethod
    def contar(self, tabla: str, *, igual: dict | None = None, en: dict[str, Iterable] | None = None) -> int:
        """Cuántas filas cumplen los filtros."""

    @abstractmethod
    def guardar(self, tabla: str, filas: list[dict], clave: str | list[str],
                actualizar: list[str] | str | None = None) -> None:
        """Inserta las filas nuevas (por ``clave``, una columna o una lista si es compuesta). En las que ya existen cambia solo las columnas de ``actualizar``:
        ``None`` las deja como están, ``"*"`` cambia todas las que traen las filas. Una fila solo cambia las columnas
        que trae (las que no trae no se ponen a NULL). Una columna que la tabla no tiene es un error (nunca se
        descarta en silencio)."""

    @abstractmethod
    def actualizar(self, tabla: str, filas: list[dict], clave: str | list[str]) -> None:
        """Cambia, en las filas que ya existen, las columnas que trae cada fila. No inserta nada."""

    @abstractmethod
    def borrar(self, tabla: str, *, igual: dict | None = None, en: dict[str, Iterable] | None = None,
               todo: bool = False) -> int:
        """Borra las filas que cumplen los filtros. Sin filtros hace falta ``todo=True``. Devuelve cuántas."""

    @abstractmethod
    @contextmanager
    def transaccion(self) -> Iterator[None]:
        """Agrupa escrituras: o entran todas o ninguna. Se puede anidar."""

    def anadir(self, tabla: str, igual: dict, *, listas: dict[str, list] | None = None,
               sumar: dict[str, Any] | None = None, poner: dict | None = None) -> int:
        """En las filas que cumplen ``igual`` y de una vez: añade elementos al final de columnas jsonb que son listas
        (``listas``), suma a columnas numéricas (``sumar``) y pone valores (``poner``). Devuelve cuántas filas cambió.

        Aquí se lee y se reescribe dentro de una transacción (vale para un proceso); ``AlmacenSupabase`` lo hace en
        un solo UPDATE, así que dos procesos que añaden a la misma fila no se pisan."""
        listas, sumar, poner = listas or {}, sumar or {}, poner or {}
        comprobar_columnas(tabla, [{**listas, **sumar, **poner}], self.columnas(tabla))
        with self.transaccion():
            filas = self.leer(tabla, igual=igual)
            for f in filas:
                cambio = {c: list(f.get(c) or []) + list(v) for c, v in listas.items()}
                cambio |= {c: _sumar(f.get(c), v) for c, v in sumar.items()}
                self.actualizar(tabla, [{**{k: f[k] for k in igual}, **cambio, **poner}], list(igual))
            return len(filas)

    # ------------------------------------------------------------ ficheros

    @abstractmethod
    def subir(self, bucket: str, clave: str, origen: Path, tipo: str | None = None) -> None:
        """Sube un fichero local (lo sobrescribe si ya existe)."""

    @abstractmethod
    def bajar(self, bucket: str, clave: str) -> Path:
        """Ruta local del fichero (lo baja a la caché si hace falta)."""

    @abstractmethod
    def listar(self, bucket: str, prefijo: str = "") -> list[tuple[str, int]]:
        """(clave, tamaño) de los ficheros bajo una carpeta del bucket, recursivo y ordenado."""

    @abstractmethod
    def borrar_ficheros(self, bucket: str, prefijo: str) -> int:
        """Borra los ficheros bajo una carpeta del bucket. Devuelve cuántos."""

    def firmar_subida(self, bucket: str, clave: str) -> dict[str, str]:
        """Permiso para que otro (el navegador) suba un fichero a esa clave: ``{"path", "token"}`` para
        ``PUT /storage/v1/object/upload/sign/<bucket>/<path>?token=…`` (la ``uploadToSignedUrl`` de supabase-js)."""
        raise AlmacenError(f"{self.descripcion} no firma subidas")

    def subir_varios(self, bucket: str, pares: list[tuple[Path, str]], hilos: int = 8) -> None:
        """Sube (fichero local, clave) en paralelo."""
        with ThreadPoolExecutor(max_workers=max(1, hilos)) as ex:
            for _ in ex.map(lambda p: self.subir(bucket, p[1], Path(p[0])), pares):
                pass

    # ------------------------------------------------------------ quién

    @property
    def usuario(self) -> str:
        """Quién escribe (uploaded_by, classified_by…): VELLUM_USUARIO o el usuario del sistema."""
        return os.environ.get("VELLUM_USUARIO") or getpass.getuser()

    def cerrar(self) -> None:
        """Libera la conexión, si la hay."""


def json_default(v):
    """Para json.dumps: fechas → texto ISO, conjuntos → listas, Decimal (columnas numeric) → número y escalares o
    arrays de numpy → Python."""
    import datetime as dt
    from decimal import Decimal
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (set, frozenset)):
        return sorted(v)
    if hasattr(v, "item") and getattr(v, "ndim", 0) == 0:
        return v.item()
    if hasattr(v, "tolist"):
        return v.tolist()
    raise TypeError(f"No se puede guardar un {type(v).__name__}")


def _sumar(actual: Any, mas: Any) -> Any:
    """actual + mas en una columna numérica (NULL cuenta como 0); con Decimal (numeric), en Decimal."""
    from decimal import Decimal
    if isinstance(mas, Decimal) or isinstance(actual, Decimal):
        return Decimal(str(actual or 0)) + Decimal(str(mas))
    return (actual or 0) + mas


def comprobar_columnas(tabla: str, filas: list[dict], conocidas: list[str]) -> list[str]:
    """Columnas que traen las filas, en el orden de la tabla. AlmacenError si alguna no existe."""
    vistas: dict[str, None] = {}
    for f in filas:
        for c in f:
            vistas.setdefault(c, None)
    sobran = [c for c in vistas if c not in conocidas]
    if sobran:
        raise AlmacenError(f"{tabla}: columnas que no existen en la tabla: {sorted(sobran)}")
    return [c for c in conocidas if c in vistas]


def claves(clave: str | list[str] | tuple[str, ...]) -> list[str]:
    """La clave como lista de columnas: una sola o compuesta (plan_members: plano + usuario)."""
    return [clave] if isinstance(clave, str) else list(clave)


def sin_repetir(filas: list[dict], clave: str | list[str]) -> list[dict]:
    """Una fila por clave (gana la última), en el orden de su primera aparición."""
    cols = claves(clave)
    por_clave: dict = {}
    for f in filas:
        k = tuple(f.get(c) for c in cols)
        if any(v is None for v in k):
            raise AlmacenError(f"Fila sin clave ({', '.join(cols)}): {dict(list(f.items())[:4])}")
        por_clave[k] = f
    return list(por_clave.values())

"""Almacén en ficheros locales, para los tests y para trabajar sin red.

    <raíz>/tablas/<tabla>.json      una lista de filas por tabla
    <raíz>/storage/<bucket>/<clave> los ficheros, con la misma clave que tendrían en Storage

Imita a Postgres en lo que importa al pipeline: solo admite tablas y columnas del esquema de ``supabase/migrations``
(si lo encuentra), rellena con nulos las columnas que no se dan y las transacciones son todo o nada. No comprueba
claves foráneas. Las fechas se guardan como texto ISO y las tuplas como listas (lo mismo que se leería de jsonb).
"""

from __future__ import annotations

import copy
import json
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .base import BUCKETS, Almacen, AlmacenError, claves, comprobar_columnas, sin_repetir
from .base import json_default as _json_default
from .esquema import Tabla, leer_esquema, leer_semillas


def _normal(fila: dict) -> dict:
    """La fila tal como volvería a leerse del disco (tuplas → listas, fechas → texto, numpy → Python)."""
    return json.loads(json.dumps(fila, default=_json_default, ensure_ascii=False))


class AlmacenLocal(Almacen):
    def __init__(self, raiz: Path | str, esquema: dict[str, Tabla] | None = None):
        self.raiz = Path(raiz)
        self.esquema = leer_esquema() if esquema is None else esquema
        self.descripcion = f"local ({self.raiz})"
        self._datos: dict[str, list[dict]] = {}
        self._sucias: set[str] = set()
        self._tx = 0
        self._copia: tuple[dict, set] | None = None
        self._semillas_cache: dict[str, list[dict]] | None = None

    # ------------------------------------------------------------ tablas

    def columnas(self, tabla: str) -> list[str]:
        if self.esquema:
            if tabla not in self.esquema:
                raise AlmacenError(f"No existe la tabla public.{tabla} (no está en supabase/migrations)")
            return list(self.esquema[tabla].columnas)
        filas = self._tabla(tabla)
        return list(dict.fromkeys(c for f in filas for c in f))

    def _tabla(self, tabla: str) -> list[dict]:
        if tabla not in self._datos:
            if self.esquema and tabla not in self.esquema:
                raise AlmacenError(f"No existe la tabla public.{tabla} (no está en supabase/migrations)")
            f = self.raiz / "tablas" / f"{tabla}.json"
            if f.exists():
                self._datos[tabla] = json.loads(f.read_text())
            else:       # tabla nueva: nace con los datos iniciales de las migraciones, como en Supabase
                cols = self.columnas(tabla) if self.esquema else None
                self._datos[tabla] = [_normal({c: s.get(c) for c in cols} if cols else s)
                                      for s in self._semillas().get(tabla, [])]
        return self._datos[tabla]

    def _semillas(self) -> dict[str, list[dict]]:
        if self._semillas_cache is None:
            self._semillas_cache = leer_semillas() if self.esquema else {}
        return self._semillas_cache

    @staticmethod
    def _cumple(f: dict, igual: dict | None, en: dict | None) -> bool:
        for c, v in (igual or {}).items():
            if f.get(c) != v:
                return False
        for c, vs in (en or {}).items():
            if f.get(c) not in vs:
                return False
        return True

    def _filtrar(self, tabla: str, igual, en) -> list[dict]:
        cols = self.columnas(tabla)
        for c in list(igual or {}) + list(en or {}):
            if c not in cols:
                raise AlmacenError(f"{tabla}: no existe la columna {c}")
        en = {c: set(vs) for c, vs in (en or {}).items()}
        return [f for f in self._tabla(tabla) if self._cumple(f, igual, en)]

    @staticmethod
    def _orden(v) -> tuple:
        """Como ORDER BY: números por valor, el resto como texto y los nulos al final."""
        if v is None:
            return (2, 0, "")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return (0, v, "")
        return (1, 0, str(v))

    def leer(self, tabla, columnas=None, *, igual=None, en=None, orden=None):
        filas = self._filtrar(tabla, igual, en)
        if orden:
            filas = sorted(filas, key=lambda f: tuple(self._orden(f.get(c)) for c in orden))
        cols = columnas or self.columnas(tabla)
        return [{c: copy.deepcopy(f.get(c)) for c in cols} for f in filas]

    def contar(self, tabla, *, igual=None, en=None):
        return len(self._filtrar(tabla, igual, en))

    def guardar(self, tabla, filas, clave, actualizar=None):
        if not filas:
            return
        conocidas = self.columnas(tabla)
        traidas = comprobar_columnas(tabla, filas, conocidas)
        ks = claves(clave)
        cambiar = [c for c in traidas if c not in ks] if actualizar == "*" else list(actualizar or [])
        with self.transaccion():
            datos = self._tabla(tabla)
            idx = {tuple(f.get(c) for c in ks): i for i, f in enumerate(datos)}
            for f in sin_repetir(filas, ks):
                f = _normal(f)
                k = tuple(f[c] for c in ks)
                i = idx.get(k)
                if i is None:
                    idx[k] = len(datos)
                    datos.append({c: f.get(c) for c in conocidas})
                else:
                    datos[i].update({c: f.get(c) for c in cambiar if c in f})
            self._sucias.add(tabla)

    def actualizar(self, tabla, filas, clave):
        if not filas:
            return
        comprobar_columnas(tabla, filas, self.columnas(tabla))
        ks = claves(clave)
        with self.transaccion():
            datos = self._tabla(tabla)
            idx = {tuple(f.get(c) for c in ks): i for i, f in enumerate(datos)}
            for f in filas:
                f = _normal(f)
                i = idx.get(tuple(f.get(c) for c in ks))
                if i is not None:
                    datos[i].update({c: v for c, v in f.items() if c not in ks})
            self._sucias.add(tabla)

    def borrar(self, tabla, *, igual=None, en=None, todo=False):
        if not (igual or en or todo):
            raise AlmacenError(f"Borrar toda la tabla {tabla} pide todo=True")
        with self.transaccion():
            quitar = {id(f) for f in self._filtrar(tabla, igual, en)}
            datos = self._tabla(tabla)
            self._datos[tabla] = [f for f in datos if id(f) not in quitar]
            self._sucias.add(tabla)
        return len(quitar)

    @contextmanager
    def transaccion(self) -> Iterator[None]:
        if self._tx == 0:
            self._copia = (copy.deepcopy(self._datos), set(self._sucias))
        self._tx += 1
        try:
            yield
        except BaseException:
            self._tx -= 1
            if self._tx == 0:
                self._datos, self._sucias = self._copia
                self._copia = None
            raise
        self._tx -= 1
        if self._tx == 0:
            self._copia = None
            self._escribir()

    def _escribir(self) -> None:
        d = self.raiz / "tablas"
        d.mkdir(parents=True, exist_ok=True)
        for t in sorted(self._sucias):
            tmp = d / f"{t}.json.part"
            tmp.write_text(json.dumps(self._datos[t], ensure_ascii=False, default=_json_default))
            tmp.replace(d / f"{t}.json")
        self._sucias.clear()

    # ------------------------------------------------------------ ficheros

    def _ruta(self, bucket: str, clave: str) -> Path:
        if bucket not in BUCKETS:
            raise AlmacenError(f"No existe el bucket {bucket} (hay {', '.join(BUCKETS)})")
        clave = clave.strip("/")
        if not clave or ".." in Path(clave).parts:
            raise AlmacenError(f"Clave no válida: {clave!r}")
        return self.raiz / "storage" / bucket / clave

    def subir(self, bucket, clave, origen, tipo=None):
        dst = self._ruta(bucket, clave)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if Path(origen).resolve() != dst.resolve():
            shutil.copyfile(origen, dst)

    def firmar_subida(self, bucket, clave):
        """En local no hay Storage al que subir: quien lo use copia el fichero con ``subir`` (tests)."""
        self._ruta(bucket, clave)                     # valida bucket y clave
        return {"path": clave.strip("/"), "token": "local"}

    def bajar(self, bucket, clave):
        p = self._ruta(bucket, clave)
        if not p.is_file():
            raise AlmacenError(f"No existe {bucket}/{clave}")
        return p

    def listar(self, bucket, prefijo=""):
        base = self.raiz / "storage" / bucket
        raiz = base / prefijo.strip("/") if prefijo.strip("/") else base
        if not raiz.is_dir():
            return []
        return sorted((str(p.relative_to(base)), p.stat().st_size) for p in raiz.rglob("*") if p.is_file())

    def borrar_ficheros(self, bucket, prefijo):
        ficheros = self.listar(bucket, prefijo)
        for clave, _ in ficheros:
            (self.raiz / "storage" / bucket / clave).unlink()
        return len(ficheros)

"""Columnas y clave de cada tabla, leídas de ``supabase/migrations``: lo usa el almacén local para comportarse como
Postgres (rechazar columnas que no existen y rellenar con nulos las que no se dan).

Solo entiende la forma en que están escritas las migraciones de vellum: ``create table if not exists public.X (`` con
una columna por línea, ``constraint pk_X primary key (col)`` y ``alter table public.X add column [if not exists]``.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

_CREATE = re.compile(r"create table if not exists public\.(\w+)\s*\((.*?)\n\);", re.S | re.I)
_COLUMN = re.compile(r"^\s*(\w+)\s+([a-z][a-z0-9_ ]*(?:\(\d+(?:,\s*\d+)?\))?(?:\[\])?)", re.I)
_PK = re.compile(r"constraint\s+\w+\s+primary key\s*\(([^)]+)\)", re.I)
_ADD = re.compile(r"alter table (?:if exists )?public\.(\w+)\s+add column (?:if not exists )?(\w+)\s+([^,;\n]+)", re.I)
_SUFFIX = re.compile(r"\s+(?:not\s+null|null|default|references|generated|check|primary|unique|constraint)\b")
_NOT_COLUMN = {"constraint", "primary", "foreign", "unique", "check", "exclude", "like"}


@dataclass
class Tabla:
    nombre: str
    columnas: dict[str, str] = field(default_factory=dict)     # columna → tipo, en orden
    clave: list[str] = field(default_factory=list)


def carpeta_migraciones() -> Path | None:
    """VELLUM_MIGRACIONES o la carpeta supabase/migrations del repo (subiendo desde este fichero y desde el cwd)."""
    env = os.environ.get("VELLUM_MIGRACIONES")
    if env:
        return Path(env) if Path(env).is_dir() else None
    for base in (Path(__file__).resolve(), Path.cwd().resolve()):
        for d in [base, *base.parents]:
            cand = d / "supabase" / "migrations"
            if cand.is_dir():
                return cand
    return None


_INSERT = re.compile(r"insert into public\.(\w+)(?:\s+as\s+\w+)?\s*\(([^)]*)\)\s*values\s*", re.I)


class _NoLiteral(ValueError):
    pass


def _valor(s: str, i: int):
    """Un literal SQL desde la posición i: 'texto', número, null, true, false, now() o array[...]::tipo[]."""
    while s[i].isspace():
        i += 1
    if s[i] == "'":
        out, i = [], i + 1
        while True:
            j = s.index("'", i)
            out.append(s[i:j])
            if s.startswith("''", j):
                out.append("'")
                i = j + 2
            else:
                return "".join(out), j + 1
    m = re.compile(r"array\s*\[", re.I).match(s, i)
    if m:
        items, i = [], m.end()
        while True:
            while s[i].isspace():
                i += 1
            if s[i] == "]":
                i += 1
                break
            v, i = _valor(s, i)
            items.append(v)
            while s[i].isspace():
                i += 1
            if s[i] == ",":
                i += 1
        cast = re.compile(r"\s*::\s*\w+(\[\])?").match(s, i)
        return items, cast.end() if cast else i
    m = re.compile(r"(null|true|false|now\(\)|-?\d+(?:\.\d+)?)", re.I).match(s, i)
    if not m:
        raise _NoLiteral(s[i:i + 30])
    tok = m.group(1).lower()
    val = {"null": None, "true": True, "false": False}.get(tok)
    if tok == "now()":
        import datetime as dt
        val = dt.datetime.now(dt.timezone.utc).isoformat()
    elif tok not in ("null", "true", "false"):
        val = float(tok) if "." in tok else int(tok)
    return val, m.end()


def leer_semillas(carpeta: Path | None = None) -> dict[str, list[dict]]:
    """Filas de los ``insert into public.X (…) values (…), …`` de las migraciones que solo llevan literales: los datos
    iniciales (perfiles de procesado…) con los que nace un almacén local, como al aplicar las migraciones."""
    carpeta = carpeta or carpeta_migraciones()
    out: dict[str, list[dict]] = {}
    if carpeta is None:
        return out
    for sql in sorted(carpeta.glob("*.sql")):
        texto = re.sub(r"(?m)^\s*--[^\n]*", "", sql.read_text())
        for m in _INSERT.finditer(texto):
            cols = [c.strip() for c in m.group(2).split(",")]
            filas, i = [], m.end()
            try:
                while True:
                    while texto[i].isspace():
                        i += 1
                    if texto[i] != "(":
                        break
                    i += 1
                    vals = []
                    while True:
                        v, i = _valor(texto, i)
                        vals.append(v)
                        while texto[i].isspace():
                            i += 1
                        i += 1
                        if texto[i - 1] == ")":
                            break
                    filas.append(dict(zip(cols, vals)))
                    while texto[i].isspace():
                        i += 1
                    if texto[i] != ",":
                        break
                    i += 1
            except (_NoLiteral, IndexError, ValueError):
                continue
            out.setdefault(m.group(1), []).extend(filas)
    return out


def leer_esquema(carpeta: Path | None = None) -> dict[str, Tabla]:
    carpeta = carpeta or carpeta_migraciones()
    tablas: dict[str, Tabla] = {}
    if carpeta is None:
        return tablas
    for sql in sorted(carpeta.glob("*.sql")):
        texto = re.sub(r"--[^\n]*", "", sql.read_text())
        for m in _CREATE.finditer(texto):
            t = tablas.setdefault(m.group(1), Tabla(m.group(1)))
            for linea in m.group(2).splitlines():
                pk = _PK.search(linea)
                if pk:
                    t.clave = [c.strip() for c in pk.group(1).split(",")]
                    continue
                c = _COLUMN.match(linea)
                if c and c.group(1).lower() not in _NOT_COLUMN:
                    t.columnas[c.group(1)] = _SUFFIX.split(c.group(2).strip().lower())[0]
        for m in _ADD.finditer(texto):
            if m.group(1) in tablas:
                tablas[m.group(1)].columnas.setdefault(m.group(2), m.group(3).strip().split()[0].lower())
    return tablas

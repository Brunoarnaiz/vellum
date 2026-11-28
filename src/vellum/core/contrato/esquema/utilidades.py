"""Rutas estables (``flatten``, ``get_path``, ``set_path``), JSON canónico, hash, valores SI y constructores cortos.

Parte de ``vellum.core.contrato.esquema`` (viene de ``ga2model/schema.py``)."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Iterator

from pydantic import BaseModel

from vellum.core.contrato import unidades as U
from .trazabilidad import (
    Angle, Integer, LEGACY_JSON_SCHEMA_VERSION, Length, Mass, Pressure, Quantity, Temperature, Text, Traced,
    Volume,
)
from .bloques import EquipmentModel


# --------------------------------------------------------------------------
# Utilidades
# --------------------------------------------------------------------------
ADMIN_PREFIXES = ("revision.", "documents", "extraction.", "schema_version", "rev")


def is_admin_path(path: str) -> bool:
    return path.startswith(ADMIN_PREFIXES)


def _walk(obj: Any, prefix: str) -> Iterator[tuple[str, Traced]]:
    if isinstance(obj, Traced):
        yield prefix, obj
        return
    if isinstance(obj, BaseModel):
        for name in type(obj).model_fields:
            child = getattr(obj, name)
            if child is None:
                continue
            p = f"{prefix}.{name}" if prefix else name
            if name == "nozzles" and isinstance(child, list):
                for n in child:
                    yield from _walk(n, f"{p}[{n.key}]")
            else:
                yield from _walk(child, p)
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            yield from _walk(item, f"{prefix}[{i}]")


def flatten(model: BaseModel) -> dict[str, Traced]:
    """Rutas estables -> campo trazado. Las boquillas se indexan por marca."""
    return dict(_walk(model, ""))


_TOKEN_RE = re.compile(r"([^.\[\]]+)|\[([^\]]+)\]")


def _tokens(path: str) -> list[tuple[str, str]]:
    """``nozzles[N3].elevation`` -> [("attr","nozzles"), ("key","N3"), ("attr","elevation")]."""
    out = []
    for m in _TOKEN_RE.finditer(path):
        out.append(("attr", m.group(1)) if m.group(1) else ("key", m.group(2)))
    return out


def _step(cur: Any, tok: tuple[str, str], prev: tuple[str, str] | None) -> Any:
    kind, name = tok
    if kind == "attr":
        return getattr(cur, name)
    if prev == ("attr", "nozzles"):
        for n in cur:
            if n.key == name:
                return n
        raise KeyError(name)
    return cur[int(name)]


def get_path(model: BaseModel, path: str) -> Any:
    cur: Any = model
    toks = _tokens(path)
    for i, tok in enumerate(toks):
        cur = _step(cur, tok, toks[i - 1] if i else None)
    return cur


def set_path(model: BaseModel, path: str, value: Any) -> None:
    toks = _tokens(path)
    cur: Any = model
    for i, tok in enumerate(toks[:-1]):
        cur = _step(cur, tok, toks[i - 1] if i else None)
    kind, name = toks[-1]
    if kind == "attr":
        setattr(cur, name, value)
    elif len(toks) > 1 and toks[-2] == ("attr", "nozzles"):
        for i, n in enumerate(cur):
            if n.key == name:
                cur[i] = value
                return
        raise KeyError(name)
    else:
        cur[int(name)] = value


def element_key(path: str) -> str:
    """Elemento al que pertenece una ruta: ``NOZZLE:N3``, ``SHELL``, ``SKIRT``..."""
    toks = _tokens(path)
    if toks[:1] == [("attr", "nozzles")] and len(toks) > 1:
        return f"NOZZLE:{toks[1][1]}"
    head = toks[0][1] if toks else ""
    if head == "platforms" and len(toks) > 1 and toks[1][0] == "key":
        return f"PLATFORM:{toks[1][1]}"
    if head == "support" and len(toks) > 1:
        return toks[1][1].upper()
    return head.upper()


def canonical_json(model: BaseModel, **kw: Any) -> str:
    return json.dumps(model.model_dump(mode="json", **kw), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def to_v1(model: EquipmentModel) -> dict[str, Any]:
    """Devuelve el JSON 1.0.0 cuando se puede conservar toda la información."""
    if model._has_v1_1_metadata():
        raise ValueError("la proyección 1.0.0 perdería estado, citas tipadas o metadatos de inferencia")
    return model.model_dump(mode="json") | {"schema_version": LEGACY_JSON_SCHEMA_VERSION}


def content_hash(model: BaseModel) -> str:
    """Hash del contenido de ingeniería (sin trazas ni confianzas): base de caché y GUIDs."""
    data = {p: (t.si_value if isinstance(t, Quantity) else t.value) for p, t in flatten(model).items()
            if not is_admin_path(p)}
    raw = json.dumps(data, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def si(field: Traced | None, unit: str | None = None) -> float | None:
    """Valor de un campo en ``unit`` (o en SI si no se indica). ``None`` si falta."""
    if field is None or not isinstance(field, Quantity) or field.si_value is None:
        return None
    return field.si_value if unit is None else U.from_si(field.si_value, unit)


def mm(field: Traced | None) -> float | None:
    return si(field, "mm")


# Constructores cortos (muestras sintéticas, tests, mutaciones)
def _kw(kw: dict) -> dict:
    kw.setdefault("confidence", 0.95)
    return kw


def length(v: float | None, unit: str = "mm", **kw: Any) -> Length:
    return Length(value=v, unit=unit if v is not None else None, **_kw(kw))


def mass(v: float | None, unit: str = "kg", **kw: Any) -> Mass:
    return Mass(value=v, unit=unit if v is not None else None, **_kw(kw))


def pressure(v: float | None, unit: str = "barg", **kw: Any) -> Pressure:
    return Pressure(value=v, unit=unit if v is not None else None, **_kw(kw))


def temperature(v: float | None, unit: str = "°C", **kw: Any) -> Temperature:
    return Temperature(value=v, unit=unit if v is not None else None, **_kw(kw))


def angle(v: float | None, unit: str = "deg", **kw: Any) -> Angle:
    return Angle(value=v, unit=unit if v is not None else None, **_kw(kw))


def volume(v: float | None, unit: str = "m3", **kw: Any) -> Volume:
    return Volume(value=v, unit=unit if v is not None else None, **_kw(kw))


def text(v: str | None, **kw: Any) -> Text:
    return Text(value=v, **_kw(kw))


def integer(v: int | None, **kw: Any) -> Integer:
    return Integer(value=v, **_kw(kw))


def nps(v: float, **kw: Any) -> Quantity:
    return Quantity(value=v, unit="in", **_kw(kw))

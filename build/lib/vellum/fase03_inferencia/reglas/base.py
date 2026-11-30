"""Tipos de la capa de inferencia: propuestas, comprobaciones, reglas y contexto.

Una **regla** mira el modelo y devuelve:

* :class:`Proposal`: un valor para un campo vacío (modo rellenar), con grado, intervalo y porqué;
* :class:`Derived`: un dato útil que no tiene campo en el esquema (dimensiones de brida, longitud de
  espárragos, proyección de pernos de anclaje), para el IFC, el informe y los agentes;
* :class:`Check`: una restricción entre campos leídos que se cumple o no (modo comprobar). Las que no se
  cumplen alimentan los faults y el diagnóstico de causa mínima.

Las reglas no tienen números de proyecto escritos en el código: los leen de :class:`Params`, que fusiona
capas de conocimiento (física < público < empresa < cliente < proyecto < equipo) y recuerda qué capa dio
cada parámetro.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Iterable, Iterator

from vellum.core.contrato import esquema as S


class Grade(str, Enum):
    A = "A"  # derivado exacto (geometría cerrada, balance de masas)
    B = "B"  # tabla o regla explícita (norma pública, nota del plano o del proyecto)
    C = "C"  # cálculo: cota o mínimo (el diseñador pudo elegir más)
    D = "D"  # prior empírico o herencia de otra revisión


class Scope(str, Enum):
    """Capas de conocimiento. Cuando dos dan un mismo parámetro, manda la de mayor precedencia."""

    PHYSICS = "physics"
    PUBLIC = "public"
    COMPANY = "company"
    CLIENT = "client"
    PROJECT = "project"
    EQUIPMENT = "equipment"


PRECEDENCE: list[Scope] = [Scope.PHYSICS, Scope.PUBLIC, Scope.COMPANY, Scope.CLIENT, Scope.PROJECT,
                           Scope.EQUIPMENT]

# confianza base de un valor inferido por grado (se multiplica por la de sus entradas)
GRADE_RELIABILITY = {Grade.A: 0.98, Grade.B: 0.92, Grade.C: 0.75, Grade.D: 0.45}


@dataclass
class Param:
    value: Any
    scope: Scope
    source: str | None = None  # cita: documento + cláusula o texto


class Params:
    """Parámetros por capas. ``get`` devuelve el de mayor precedencia y deja rastro de su capa."""

    def __init__(self) -> None:
        self._layers: dict[Scope, dict[str, Param]] = {s: {} for s in PRECEDENCE}

    def set(self, key: str, value: Any, scope: Scope | str, source: str | None = None) -> None:
        self._layers[Scope(scope)][key] = Param(value, Scope(scope), source)

    def update(self, values: dict[str, Any], scope: Scope | str, source: str | None = None) -> None:
        for k, v in values.items():
            if isinstance(v, dict) and "value" in v:
                self.set(k, v["value"], scope, v.get("source", source))
            else:
                self.set(k, v, scope, source)

    def param(self, key: str) -> Param | None:
        for s in reversed(PRECEDENCE):
            if key in self._layers[s]:
                return self._layers[s][key]
        return None

    def get(self, key: str, default: Any = None) -> Any:
        p = self.param(key)
        return default if p is None else p.value

    def items(self) -> Iterator[tuple[str, Param]]:
        keys = {k for layer in self._layers.values() for k in layer}
        for k in sorted(keys):
            p = self.param(k)
            if p is not None:
                yield k, p

    def copy(self) -> "Params":
        out = Params()
        for s, layer in self._layers.items():
            out._layers[s] = dict(layer)
        return out


@dataclass
class Proposal:
    path: str
    value: Any
    unit: str | None
    grade: Grade
    rule_id: str
    scope: Scope
    inputs: list[str]
    explanation: str
    source: str | None = None
    p05: float | None = None  # en la unidad de ``unit``
    p95: float | None = None
    alternatives: dict[str, float] = field(default_factory=dict)
    confidence: float | None = None  # si None: fiabilidad del grado × mínima confianza de entradas


@dataclass
class Derived:
    """Dato calculado que no tiene campo en el esquema (para IFC, informe y agentes)."""

    key: str  # "nozzles[N3].stud_length"
    value: Any
    unit: str | None
    grade: Grade
    rule_id: str
    scope: Scope
    inputs: list[str]
    explanation: str
    source: str | None = None


@dataclass
class Check:
    """Restricción entre campos. ``ok`` False = incoherencia; ``fields`` son los sospechosos posibles."""

    rule_id: str
    fields: list[str]
    ok: bool
    message: str
    scope: Scope = Scope.PHYSICS
    severity: str = "warning"  # warning | error
    source: str | None = None
    expected: Any = None
    actual: Any = None
    hypothesis: str | None = None  # explicación más probable, si la regla la sabe


@dataclass(frozen=True)
class RuleSpec:
    id: str
    title: str
    grade: Grade
    scope: Scope
    targets: tuple[str, ...]  # patrones de ruta que puede rellenar o comprobar
    source: str | None = None  # norma pública, libro o «parámetro de proyecto»
    kind: str = "fill"  # fill | check | derive


RuleFn = Callable[["Context"], Iterable[Proposal | Derived | Check]]


class Context:
    """Lo que ve una regla: el modelo, los parámetros y utilidades de lectura."""

    def __init__(self, model: S.EquipmentModel, params: Params):
        self.model = model
        self.params = params
        self._flat: dict[str, S.Traced] | None = None

    @property
    def flat(self) -> dict[str, S.Traced]:
        if self._flat is None:
            self._flat = S.flatten(self.model)
        return self._flat

    def refresh(self) -> None:
        self._flat = None

    def field(self, path: str) -> S.Traced | None:
        return self.flat.get(path)

    def has(self, path: str) -> bool:
        f = self.field(path)
        return f is not None and f.value is not None

    def empty(self, path: str) -> bool:
        f = self.field(path)
        return f is not None and f.value is None

    def conf(self, paths: Iterable[str]) -> float:
        cs = [self.flat[p].confidence for p in paths if p in self.flat and self.flat[p].value is not None]
        return min(cs) if cs else 1.0

    def param_scope(self, key: str, default: Scope = Scope.PUBLIC) -> tuple[Any, Scope, str | None]:
        p = self.params.param(key)
        return (None, default, None) if p is None else (p.value, p.scope, p.source)

    def inputs_hash(self, paths: Iterable[str]) -> str:
        vals = {p: (self.flat[p].value if p in self.flat else None) for p in sorted(paths)}
        return hashlib.sha1(json.dumps(vals, default=str, sort_keys=True).encode()).hexdigest()[:16]

"""Registro de reglas y carga de los parámetros por capas.

Las reglas son funciones decoradas con :func:`rule`. Sus números (umbrales, factores, tablas) no van en el
código: se leen de :class:`~vellum.fase03_inferencia.reglas.base.Params`, que se carga de

1. ``conocimiento.yaml`` (capas física y pública, más los huecos que rellena la empresa);
2. un YAML de empresa, cliente o proyecto (``--rules``), con la misma forma;
3. las notas de los planos (:mod:`vellum.fase03_inferencia.reglas.notas`), capa proyecto o equipo, con cita literal.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from vellum.fase03_inferencia.reglas.base import Params, RuleFn, RuleSpec, Scope

REGISTRY: list[tuple[RuleSpec, RuleFn]] = []

KNOWLEDGE_FILE = Path(__file__).with_name("conocimiento.yaml")


def rule(spec: RuleSpec):
    def deco(fn: RuleFn) -> RuleFn:
        if any(s.id == spec.id for s, _ in REGISTRY):
            raise ValueError(f"regla duplicada: {spec.id}")
        REGISTRY.append((spec, fn))
        return fn

    return deco


def rules(kind: str | None = None) -> list[tuple[RuleSpec, RuleFn]]:
    _load_rule_modules()
    return [(s, f) for s, f in REGISTRY if kind is None or s.kind == kind]


def _load_rule_modules() -> None:
    from vellum.fase03_inferencia.reglas.catalogo import diseno, geometria, fondos, boquillas, soporte, soldaduras  # noqa: F401


def load_layers(data: dict[str, Any], params: Params) -> Params:
    """``{"public": {...}, "company": {...}, "project": {...}}`` → capas. Cada valor puede ser
    ``{value, source}`` o el valor directo; ``_source`` en una capa es la cita por defecto."""
    for scope_name, values in (data or {}).items():
        if scope_name.startswith("_") or not isinstance(values, dict):
            continue
        scope = Scope(scope_name)
        default_src = values.get("_source")
        params.update({k: v for k, v in values.items() if not k.startswith("_")}, scope, default_src)
    return params


def default_params() -> Params:
    data = yaml.safe_load(KNOWLEDGE_FILE.read_text(encoding="utf-8"))
    return load_layers(data, Params())


def params_from(paths: list[str | Path] | None = None, extra: dict[str, Any] | None = None) -> Params:
    p = default_params()
    for path in paths or []:
        load_layers(yaml.safe_load(Path(path).read_text(encoding="utf-8")), p)
    if extra:
        load_layers(extra, p)
    return p

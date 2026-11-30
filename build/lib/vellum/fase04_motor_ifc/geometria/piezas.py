"""Piezas del modelo paramétrico: supuestos, puertos, componentes y el ensamblaje del equipo.

Viene de hack-tc03: la cabecera de ``ga2model/geometry/families.py`` (colores, ``Assumption``, ``Port``,
``Component``, ``Assembly`` y el contexto que registra los valores por defecto como supuestos).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import trimesh

from vellum.core.contrato import esquema as S
from vellum.core.contrato.esquema import EquipmentModel, mm

from .primitivas import Solid, merge


# Colores por tipo de pieza (RGB 0-1): sobrio, acero y azul marino
COLORS: dict[str, tuple[float, float, float]] = {
    "shell": (0.72, 0.75, 0.79),
    "cone": (0.72, 0.75, 0.79),
    "head": (0.66, 0.70, 0.75),
    "nozzle": (0.95, 0.62, 0.18),
    "skirt": (0.42, 0.46, 0.52),
    "base_ring": (0.30, 0.33, 0.38),
    "saddle": (0.42, 0.46, 0.52),
    "leg": (0.42, 0.46, 0.52),
    "baseplate": (0.30, 0.33, 0.38),
    "casing": (0.10, 0.23, 0.45),
    "driver": (0.25, 0.42, 0.62),
    "coupling": (0.55, 0.58, 0.62),
    "pedestal": (0.42, 0.46, 0.52),
    "platform": (0.85, 0.75, 0.25),
    "envelope": (0.62, 0.66, 0.72),
}


@dataclass
class Assumption:
    path: str
    value: Any
    reason: str


@dataclass
class Port:
    mark: str
    position: np.ndarray  # centro de la cara de brida (mm)
    direction: np.ndarray  # unitario, hacia fuera del equipo
    nps: float | None = None
    rating: int | None = None
    flow: str = "SOURCEANDSINK"
    facing: str | None = None
    schedule: str | None = None
    service: str | None = None
    flange_type: str | None = None
    connected_tag: str | None = None


@dataclass
class Component:
    key: str  # estable: SHELL, HEAD:TOP, NOZZLE:N3, SKIRT, SADDLE:1...
    kind: str
    name: str
    solids: list[Solid]
    field_paths: list[str] = field(default_factory=list)
    props: dict[str, Any] = field(default_factory=dict)
    port: Port | None = None
    assumptions: list[Assumption] = field(default_factory=list)

    @property
    def color(self) -> tuple[float, float, float]:
        return COLORS.get(self.kind, (0.6, 0.6, 0.6))

    def mesh(self) -> trimesh.Trimesh:
        return merge(self.solids)


@dataclass
class Assembly:
    model: EquipmentModel
    components: list[Component]
    origin: str
    datum_offset: float  # z del datum en el sistema BTL (z_datum = z_btl - offset)
    assumptions: list[Assumption]
    warnings: list[str]

    def component(self, key: str) -> Component | None:
        return next((c for c in self.components if c.key == key), None)

    def mesh(self) -> trimesh.Trimesh:
        return trimesh.util.concatenate([c.mesh() for c in self.components])

    @property
    def ports(self) -> list[Port]:
        return [c.port for c in self.components if c.port is not None]


class _Ctx:
    """Lectura de campos con valores por defecto registrados como supuestos."""

    def __init__(self, model: EquipmentModel):
        self.m = model
        self.assumptions: list[Assumption] = []
        self.warnings: list[str] = []

    def get(self, field: S.Traced | None, path: str, default: float | None, reason: str) -> float | None:
        v = mm(field) if isinstance(field, S.Length) else (
            field.si_value if isinstance(field, S.Quantity) else (field.value if field is not None else None))
        if v is None:
            if default is not None:
                self.assumptions.append(Assumption(path, default, reason))
            return default
        return float(v)

    def angle(self, field: S.Angle | None, path: str, default: float, reason: str) -> float:
        if field is None or field.si_value is None:
            self.assumptions.append(Assumption(path, default, reason))
            return default
        return float(field.si_value)

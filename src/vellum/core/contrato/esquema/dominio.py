"""Enumeraciones de dominio (tipo de equipo, fondo, soporte, boquilla, datum…) y sus campos trazados.

Parte de ``vellum.core.contrato.esquema`` (viene de ``ga2model/schema.py``)."""
from __future__ import annotations

from enum import Enum


from .trazabilidad import Traced


# --------------------------------------------------------------------------
# Enumeraciones de dominio
# --------------------------------------------------------------------------
class EquipmentType(str, Enum):
    VERTICAL_VESSEL = "vertical_vessel"
    HORIZONTAL_VESSEL = "horizontal_vessel"
    COLUMN = "column"
    STORAGE_TANK = "storage_tank"
    HEAT_EXCHANGER = "heat_exchanger"  # carcasa horizontal con cunas
    PUMP = "pump"
    COMPRESSOR = "compressor"
    OTHER = "other"


class HeadType(str, Enum):
    ELLIPSOIDAL_2_1 = "ellipsoidal_2_1"
    HEMISPHERICAL = "hemispherical"
    TORISPHERICAL_ASME = "torispherical_asme"  # F&D: Rc = D, rk = 6 % D
    TORISPHERICAL_80_10 = "torispherical_80_10"  # Rc = 0,8 D, rk = 10 % D
    KLOPPER = "klopper"  # DIN 28011: Rc = D, rk = 10 % D
    KORBBOGEN = "korbbogen"  # DIN 28013: Rc = 0,8 D, rk = 15,4 % D
    CONICAL = "conical"
    FLAT = "flat"
    CONE_ROOF = "cone_roof"  # techo cónico de tanque
    DOME_ROOF = "dome_roof"  # techo de domo de tanque
    NONE = "none"


class HeadTypeField(Traced):
    value: HeadType | None = None


class SupportType(str, Enum):
    SKIRT = "skirt"
    SADDLES = "saddles"
    LEGS = "legs"
    LUGS = "lugs"
    FLAT_BOTTOM = "flat_bottom"  # tanque apoyado en cimentación
    BASEPLATE = "baseplate"  # bancada de máquina
    NONE = "none"


class SupportTypeField(Traced):
    value: SupportType | None = None


class EquipmentTypeField(Traced):
    value: EquipmentType | None = None


class NozzleLocation(str, Enum):
    SHELL = "shell"
    TOP_HEAD = "top_head"  # en horizontales: fondo del extremo opuesto a la referencia
    BOTTOM_HEAD = "bottom_head"  # en horizontales: fondo del extremo de referencia
    ROOF = "roof"
    CASING = "casing"  # máquinas


class NozzleLocationField(Traced):
    value: NozzleLocation | None = None


class NozzleDirection(str, Enum):
    RADIAL = "radial"  # perpendicular al eje, según la orientación
    AXIAL = "axial"  # paralela al eje, hacia fuera del fondo
    UP = "up"
    DOWN = "down"
    CUSTOM = "custom"  # usa direction_vector


class NozzleDirectionField(Traced):
    value: NozzleDirection | None = None


class ElevationDatum(str, Enum):
    BTL = "btl"  # línea de tangencia inferior (o de referencia en horizontales)
    BASE = "base"  # cara inferior del anillo base / bancada / silletas
    GRADE = "grade"  # cota de planta: base = datum_elevation
    AXIS = "axis"  # eje (horizontales)


class ElevationDatumField(Traced):
    value: ElevationDatum | None = None


class ProjectionReference(str, Enum):
    AXIS = "axis"  # desde el eje del equipo a la cara de brida
    SHELL_OD = "shell_od"  # desde la superficie exterior de la envolvente
    TANGENT_LINE = "tangent_line"  # boquillas de fondo: desde la línea de tangencia
    HEAD_APEX = "head_apex"  # desde el vértice exterior del fondo


class ProjectionReferenceField(Traced):
    value: ProjectionReference | None = None

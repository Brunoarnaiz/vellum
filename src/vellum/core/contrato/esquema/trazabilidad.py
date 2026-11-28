"""Trazabilidad de cada dato: método, estado, cita al plano, inferencia y los campos ``Traced`` con su dimensión física.

Parte de ``vellum.core.contrato.esquema`` (viene de ``ga2model/schema.py``)."""
from __future__ import annotations

from enum import Enum
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from vellum.core.contrato import unidades as U


LEGACY_JSON_SCHEMA_VERSION = "1.0.0"
SCHEMA_VERSION = LEGACY_JSON_SCHEMA_VERSION  # etiqueta IFC existente, independiente del JSON emitido
JSON_SCHEMA_VERSION = "1.1.0"


# --------------------------------------------------------------------------
# Trazabilidad
# --------------------------------------------------------------------------
class Method(str, Enum):
    VECTOR_TEXT = "vector_text"  # palabra del PDF vectorial
    OCR = "ocr"  # Document Intelligence u otro OCR
    TABLE = "table"  # celda de una tabla (boquillas, hoja de datos)
    EXCEL = "excel"
    VLM = "vlm"  # modelo de visión que devolvió ids de palabra
    MANUAL = "manual"  # tecleado por un ingeniero
    INFERRED = "inferred"  # valor estándar rellenado (no leído)
    COMPUTED = "computed"  # derivado de otros campos
    REFERENCE_IFC = "reference_ifc"
    SYNTHETIC = "synthetic"  # generador de revisiones sintéticas / muestras


class Status(str, Enum):
    DRAFT = "borrador"
    VALIDATED = "validado"
    CORRECTED = "corregido"


class ValueState(str, Enum):
    """Estado de lo leído en el documento."""

    VALUE = "VALUE"
    HOLD = "HOLD"
    TBD = "TBD"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    NOT_OBSERVED = "NOT_OBSERVED"


_NO_VALUE_STATES = (ValueState.HOLD, ValueState.TBD, ValueState.NOT_APPLICABLE, ValueState.NOT_OBSERVED)
_INFERENCE_METHODS = (Method.INFERRED, Method.COMPUTED)


class DocType(str, Enum):
    GA = "GA"  # plano de disposición general
    HDM = "HDM"  # hoja de datos mecánica
    VESOR = "VESOR"  # orientaciones del recipiente
    DATASHEET = "DATASHEET"
    VENDOR = "VENDOR"
    STRUCTURE = "ESTRUCTURA"
    OTHER = "OTHER"


class Box(BaseModel):
    """Caja en coordenadas de página PDF (puntos, origen arriba-izquierda, como PyMuPDF)."""

    model_config = ConfigDict(frozen=True)
    x0: float
    y0: float
    x1: float
    y1: float

    def center(self) -> tuple[float, float]:
        return ((self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2)

    def iou(self, other: "Box") -> float:
        ix = max(0.0, min(self.x1, other.x1) - max(self.x0, other.x0))
        iy = max(0.0, min(self.y1, other.y1) - max(self.y0, other.y0))
        inter = ix * iy
        a = (self.x1 - self.x0) * (self.y1 - self.y0)
        b = (other.x1 - other.x0) * (other.y1 - other.y0)
        return inter / (a + b - inter) if inter > 0 else 0.0


class RefType(str, Enum):
    SPAN = "SPAN"
    TABLE_CELL = "TABLE_CELL"
    REGION = "REGION"
    TILE = "TILE"


class EvidenceRef(BaseModel):
    """Localizador de evidencia documental en su generación de preprocesado."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        json_schema_extra={
            "if": {"properties": {"ref_type": {"const": "TABLE_CELL"}}},
            "then": {
                "required": ["row", "col"],
                "properties": {"row": {"type": "integer"}, "col": {"type": "integer"}},
            },
            "else": {"properties": {"row": {"type": "null"}, "col": {"type": "null"}}},
        },
    )

    ref_type: RefType
    ref_id: str = Field(pattern=r"\S")  # id original, sin conversión ni hash
    page_id: str | None = Field(None, pattern=r"\S")
    preproc_version: str | None = Field(None, pattern=r"\S")
    box: Box | None = None
    row: int | None = Field(None, ge=0, strict=True)  # solo TABLE_CELL, base 0
    col: int | None = Field(None, ge=0, strict=True)

    @model_validator(mode="after")
    def _cell_coordinates(self) -> "EvidenceRef":
        if self.ref_type == RefType.TABLE_CELL:
            if self.row is None or self.col is None:
                raise ValueError("una cita TABLE_CELL necesita fila y columna")
        elif self.row is not None or self.col is not None:
            raise ValueError("fila y columna solo se admiten en citas TABLE_CELL")
        return self


class Source(BaseModel):
    doc: str  # id del documento (nombre de fichero o sha256 corto)
    doc_type: DocType | None = None
    rev: str | None = None
    page: int | None = None  # 1-based
    boxes: list[Box] = Field(default_factory=list)
    word_ids: list[int] = Field(default_factory=list)
    text: str | None = None  # texto literal leído (para evidencia)
    refs: list[EvidenceRef] = Field(default_factory=list)

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler):
        data = handler(self)
        if not self.refs:
            data.pop("refs", None)
        return data


class Conflict(BaseModel):
    """Lectura alternativa que discrepa (otro documento, otra pasada, otro modelo)."""

    value: Any
    unit: str | None = None
    si_value: float | None = None
    source: Source | None = None
    note: str | None = None


class Inference(BaseModel):
    """Por qué un valor no leído tiene el valor que tiene (capa de inferencia, ``vellum.fase03_inferencia.reglas``).

    ``grade``: A derivado exacto · B tabla o regla del plano/proyecto · C cálculo (cota o mínimo)
    · D prior o herencia. ``scope``: capa de conocimiento que fijó la regla (equipo, proyecto,
    cliente, empresa, público, física). Un valor inferido nace siempre en ``borrador``.
    """

    model_config = ConfigDict(extra="forbid")

    grade: Literal["A", "B", "C", "D"]
    rule_id: str = Field(pattern=r"\S")  # "FLANGE.TYPE_BY_SIZE@1"
    scope: str = "physics"
    source: str | None = None  # norma, cláusula o nota del plano de la que sale la regla
    inputs: list[str] = Field(default_factory=list)  # rutas de las entradas usadas
    inputs_hash: str | None = None  # sha de los valores de entrada (reproducible)
    p05: float | None = None  # intervalo en SI
    p95: float | None = None
    alternatives: dict[str, float] = Field(default_factory=dict)  # categóricos: {"150": 0.7, "300": 0.3}
    explanation: str = ""


class Traced(BaseModel):
    model_config = ConfigDict(
        validate_assignment=False,
        extra="forbid",
        json_schema_extra={
            "allOf": [
                {
                    "if": {"required": ["value_state"], "properties": {"value_state": {"const": "VALUE"}}},
                    "then": {"required": ["value"], "properties": {"value": {"not": {"type": "null"}}}},
                },
                {
                    "if": {
                        "required": ["value_state"],
                        "properties": {"value_state": {"enum": list(_NO_VALUE_STATES)}},
                    },
                    "then": {"properties": {"value": {"type": "null"}, "si_value": {"type": "null"}}},
                },
                {
                    "if": {"required": ["inference"], "properties": {"inference": {"type": "object"}}},
                    "then": {
                        "required": ["value", "method"],
                        "properties": {"value": {"not": {"type": "null"}}, "method": {"enum": list(_INFERENCE_METHODS)}},
                    },
                },
            ],
        },
    )

    value: Any = None
    unit: str | None = None
    si_value: float | None = None
    source: Source | None = None
    also_in: list[Source] = Field(default_factory=list)  # corroboraciones
    confidence: float = Field(0.5, ge=0.0, le=1.0)
    method: Method = Method.VECTOR_TEXT
    status: Status = Status.DRAFT
    reason: str | None = None  # por qué es null, inferido o dudoso
    signals: dict[str, float] = Field(default_factory=dict)
    conflicts: list[Conflict] = Field(default_factory=list)
    value_state: ValueState | None = None
    inference: Inference | None = None  # solo si method == inferred

    DIMENSION: ClassVar[str | None] = None

    @property
    def is_null(self) -> bool:
        return self.value is None

    def __setattr__(self, name: str, value: Any) -> None:
        if name == "value_state":
            value = ValueState(value) if value is not None else None
            self._check_value_state(value, self.value, self.si_value)
        elif name in {"value", "si_value"} and self.value_state is not None:
            next_value = value if name == "value" else self.value
            next_si_value = value if name == "si_value" else self.si_value
            self._check_value_state(self.value_state, next_value, next_si_value)
        super().__setattr__(name, value)

    @staticmethod
    def _check_value_state(state: ValueState | None, value: Any, si_value: float | None) -> None:
        state = ValueState(state) if state is not None else None
        if state == ValueState.VALUE and value is None:
            raise ValueError("value_state VALUE requiere un valor")
        if state in _NO_VALUE_STATES and (value is not None or si_value is not None):
            raise ValueError(f"value_state {state.value} requiere value y si_value nulos")

    @model_validator(mode="after")
    def _validate_metadata(self) -> "Traced":
        self._check_value_state(self.value_state, self.value, self.si_value)
        if self.inference is not None and (self.value is None or self.method not in _INFERENCE_METHODS):
            raise ValueError("inference requiere un valor inferido o calculado")
        return self

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler):
        self._validate_metadata()
        data = handler(self)
        if self.value_state is None:
            data.pop("value_state", None)
        if self.inference is None:
            data.pop("inference", None)
        return data


class Quantity(Traced):
    value: float | None = None

    @model_validator(mode="after")
    def _si(self) -> "Quantity":
        if self.value is None:
            return self
        if self.unit is None:
            if self.si_value is None:
                raise ValueError(f"{type(self).__name__}: valor sin unidad")
            return self
        dim = U.dimension_of(self.unit)
        if dim is None:
            raise ValueError(f"unidad desconocida: {self.unit!r}")
        if self.DIMENSION and dim != self.DIMENSION:
            raise ValueError(f"{type(self).__name__} espera {self.DIMENSION}, unidad {self.unit!r} es {dim}")
        if self.si_value is None:
            self.si_value = U.to_si(float(self.value), self.unit)
        return self

    def to(self, unit: str) -> float | None:
        if self.si_value is None:
            return None
        return U.from_si(self.si_value, unit)

    def display(self) -> tuple[float | None, str]:
        dim = self.DIMENSION or (U.dimension_of(self.unit) if self.unit else None) or "dimensionless"
        if self.si_value is None:
            return None, U.DIMENSIONS[dim][1]
        return U.si_to_display(self.si_value, dim)


class Length(Quantity):
    DIMENSION: ClassVar[str | None] = "length"


class Mass(Quantity):
    DIMENSION: ClassVar[str | None] = "mass"


class Pressure(Quantity):
    DIMENSION: ClassVar[str | None] = "pressure"


class Temperature(Quantity):
    DIMENSION: ClassVar[str | None] = "temperature"


class Angle(Quantity):
    DIMENSION: ClassVar[str | None] = "angle"


class Volume(Quantity):
    DIMENSION: ClassVar[str | None] = "volume"


class Density(Quantity):
    DIMENSION: ClassVar[str | None] = "density"


class Ratio(Quantity):
    DIMENSION: ClassVar[str | None] = "dimensionless"


class Text(Traced):
    value: str | None = None


class Integer(Traced):
    value: int | None = None


class Flag(Traced):
    value: bool | None = None

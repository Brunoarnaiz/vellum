"""Bloques del equipo (carcasa, fondos, soporte, boquillas, diseño…) y ``EquipmentModel``.

Parte de ``vellum.core.contrato.esquema`` (viene de ``ga2model/schema.py``)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from .trazabilidad import (
    Angle, Density, DocType, Flag, Integer, JSON_SCHEMA_VERSION, LEGACY_JSON_SCHEMA_VERSION, Length, Mass, Method,
    Pressure, Quantity, Ratio, Temperature, Text, Volume,
)
from .dominio import (
    ElevationDatum, ElevationDatumField, EquipmentType, EquipmentTypeField, HeadTypeField, NozzleDirectionField,
    NozzleLocation, NozzleLocationField, ProjectionReference, ProjectionReferenceField, SupportTypeField,
)


# --------------------------------------------------------------------------
# Bloques del equipo
# --------------------------------------------------------------------------
def _L() -> Length:
    return Length()


class _Block(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DocumentRef(_Block):
    doc: str
    doc_type: DocType = DocType.OTHER
    number: str | None = None
    rev: str | None = None
    title: str | None = None
    sha256: str | None = None
    pages: int | None = None
    vector: bool | None = None


class RevisionInfo(_Block):
    """Datos administrativos: no son cambios de ingeniería."""

    letter: Text = Field(default_factory=Text)
    date: Text = Field(default_factory=Text)
    description: Text = Field(default_factory=Text)
    drawing_number: Text = Field(default_factory=Text)
    purchase_order: Text = Field(default_factory=Text)
    drawn_by: Text = Field(default_factory=Text)
    checked_by: Text = Field(default_factory=Text)
    approved_by: Text = Field(default_factory=Text)
    notes: list[Text] = Field(default_factory=list)


class Conventions(_Block):
    """Convenciones del plano. Se leen de cada plano, no se asumen."""

    elevation_datum: ElevationDatumField = Field(
        default_factory=lambda: ElevationDatumField(value=ElevationDatum.BTL, method=Method.INFERRED, confidence=0.3)
    )
    datum_elevation: Length = Field(default_factory=_L)  # cota de la base si datum = GRADE
    orientation_zero: Angle = Field(
        default_factory=lambda: Angle(value=0.0, unit="deg", method=Method.INFERRED, confidence=0.3,
                                      reason="0° = norte de planta (+Y) por defecto")
    )  # acimut del 0° del plano medido desde +Y en sentido horario
    orientation_clockwise: Flag = Field(
        default_factory=lambda: Flag(value=True, method=Method.INFERRED, confidence=0.3)
    )  # sentido de los ángulos vistos desde arriba
    projection_reference: ProjectionReferenceField = Field(
        default_factory=lambda: ProjectionReferenceField(value=ProjectionReference.AXIS, method=Method.INFERRED,
                                                         confidence=0.3)
    )
    head_projection_reference: ProjectionReferenceField = Field(
        default_factory=lambda: ProjectionReferenceField(value=ProjectionReference.TANGENT_LINE,
                                                         method=Method.INFERRED, confidence=0.3)
    )


class ShellSection(_Block):
    """Tramo de envolvente (columnas con cambios de diámetro). De abajo arriba."""

    kind: Text = Field(default_factory=lambda: Text(value="cylinder"))  # cylinder | cone
    inside_diameter: Length = Field(default_factory=_L)  # cono: diámetro inferior
    inside_diameter_top: Length = Field(default_factory=_L)  # solo conos
    thickness: Length = Field(default_factory=_L)
    length: Length = Field(default_factory=_L)


class Shell(_Block):
    inside_diameter: Length = Field(default_factory=_L)
    outside_diameter: Length = Field(default_factory=_L)
    thickness: Length = Field(default_factory=_L)
    tangent_length: Length = Field(default_factory=_L)  # TL-TL
    sections: list[ShellSection] = Field(default_factory=list)


class Head(_Block):
    type: HeadTypeField = Field(default_factory=HeadTypeField)
    thickness: Length = Field(default_factory=_L)
    crown_radius: Length = Field(default_factory=_L)
    knuckle_radius: Length = Field(default_factory=_L)
    cone_half_angle: Angle = Field(default_factory=Angle)
    small_end_diameter: Length = Field(default_factory=_L)  # cónicos
    straight_flange: Length = Field(default_factory=_L)
    depth: Length = Field(default_factory=_L)  # profundidad interior, si el plano la da


class Skirt(_Block):
    height: Length = Field(default_factory=_L)  # base del anillo -> TL inferior
    outside_diameter: Length = Field(default_factory=_L)  # por defecto = OD envolvente
    thickness: Length = Field(default_factory=_L)
    base_ring_od: Length = Field(default_factory=_L)
    base_ring_id: Length = Field(default_factory=_L)
    base_ring_thickness: Length = Field(default_factory=_L)
    bolt_circle: Length = Field(default_factory=_L)
    bolt_count: Integer = Field(default_factory=Integer)
    bolt_size: Text = Field(default_factory=Text)


class Saddles(_Block):
    count: Integer = Field(default_factory=lambda: Integer(value=2, method=Method.INFERRED, confidence=0.5))
    positions: list[Length] = Field(default_factory=list)  # desde la TL de referencia
    axis_height: Length = Field(default_factory=_L)  # base de silleta -> eje
    width: Length = Field(default_factory=_L)  # a lo largo del eje
    base_length: Length = Field(default_factory=_L)  # transversal al eje
    contact_angle: Angle = Field(default_factory=Angle)


class Legs(_Block):
    count: Integer = Field(default_factory=Integer)
    height: Length = Field(default_factory=_L)  # base -> TL inferior
    size: Length = Field(default_factory=_L)  # diámetro o canto del perfil
    profile: Text = Field(default_factory=Text)  # pipe | angle | H
    circle_diameter: Length = Field(default_factory=_L)  # por defecto = OD envolvente
    start_orientation: Angle = Field(default_factory=Angle)


class Support(_Block):
    type: SupportTypeField = Field(default_factory=SupportTypeField)
    skirt: Skirt | None = None
    saddles: Saddles | None = None
    legs: Legs | None = None


class Package(_Block):
    """Envolvente simplificada de bomba o compresor."""

    baseplate_length: Length = Field(default_factory=_L)
    baseplate_width: Length = Field(default_factory=_L)
    baseplate_height: Length = Field(default_factory=_L)
    shaft_height: Length = Field(default_factory=_L)  # base -> eje
    casing_length: Length = Field(default_factory=_L)
    casing_diameter: Length = Field(default_factory=_L)
    driver_length: Length = Field(default_factory=_L)
    driver_diameter: Length = Field(default_factory=_L)
    coupling_length: Length = Field(default_factory=_L)


class Nozzle(_Block):
    mark: Text
    size: Quantity = Field(default_factory=Quantity)  # NPS (unidad "in") o DN (unidad "mm")
    size_system: Text = Field(default_factory=lambda: Text(value="NPS", method=Method.INFERRED, confidence=0.8))  # NPS | DN
    rating: Integer = Field(default_factory=Integer)  # clase ASME (150, 300...) o PN
    rating_system: Text = Field(default_factory=lambda: Text(value="ASME", method=Method.INFERRED, confidence=0.8))
    facing: Text = Field(default_factory=Text)  # RF | RTJ | FF
    flange_type: Text = Field(default_factory=Text)  # WN | SO | LWN | BLIND
    schedule: Text = Field(default_factory=Text)
    service: Text = Field(default_factory=Text)
    location: NozzleLocationField = Field(default_factory=lambda: NozzleLocationField(value=NozzleLocation.SHELL))
    direction: NozzleDirectionField = Field(default_factory=NozzleDirectionField)
    direction_vector: list[float] | None = None
    elevation: Length = Field(default_factory=_L)  # estación a lo largo del eje desde el datum
    orientation: Angle = Field(default_factory=Angle)
    projection: Length = Field(default_factory=_L)
    radial_offset: Length = Field(default_factory=_L)  # boquillas de fondo, distancia al eje
    position_x: Length = Field(default_factory=_L)  # máquinas
    position_y: Length = Field(default_factory=_L)
    neck_outside_diameter: Length = Field(default_factory=_L)

    @property
    def key(self) -> str:
        return str(self.mark.value)


class Weights(_Block):
    empty: Mass = Field(default_factory=Mass)
    operating: Mass = Field(default_factory=Mass)
    test: Mass = Field(default_factory=Mass)
    shipping: Mass = Field(default_factory=Mass)


class CenterOfGravity(_Block):
    elevation: Length = Field(default_factory=_L)
    x: Length = Field(default_factory=_L)
    y: Length = Field(default_factory=_L)


class Design(_Block):
    code: Text = Field(default_factory=Text)
    design_pressure: Pressure = Field(default_factory=Pressure)
    external_pressure: Pressure = Field(default_factory=Pressure)
    design_temperature: Temperature = Field(default_factory=Temperature)
    min_design_temperature: Temperature = Field(default_factory=Temperature)
    operating_pressure: Pressure = Field(default_factory=Pressure)
    operating_temperature: Temperature = Field(default_factory=Temperature)
    test_pressure: Pressure = Field(default_factory=Pressure)
    corrosion_allowance: Length = Field(default_factory=_L)
    joint_efficiency: Ratio = Field(default_factory=Ratio)
    material_shell: Text = Field(default_factory=Text)
    material_heads: Text = Field(default_factory=Text)
    material_nozzles: Text = Field(default_factory=Text)
    material_skirt: Text = Field(default_factory=Text)
    fluid: Text = Field(default_factory=Text)
    fluid_density: Density = Field(default_factory=Density)
    capacity: Volume = Field(default_factory=Volume)
    insulation_thickness: Length = Field(default_factory=_L)
    radiography: Text = Field(default_factory=Text)
    pwht: Flag = Field(default_factory=Flag)


class Platform(_Block):
    elevation: Length = Field(default_factory=_L)
    orientation_from: Angle = Field(default_factory=Angle)
    orientation_to: Angle = Field(default_factory=Angle)
    width: Length = Field(default_factory=_L)


class ExtractionMeta(_Block):
    pipeline_version: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    run_id: str | None = None
    created_at: str | None = None


def _current_equipment_schema(schema: dict[str, Any]) -> None:
    # El lector Python admite ambos formatos. Se publica un esquema distinto por versión.
    version = schema["properties"]["schema_version"]
    version.pop("enum", None)
    version["const"] = JSON_SCHEMA_VERSION
    schema["required"].insert(0, "schema_version")


class EquipmentModel(_Block):
    model_config = ConfigDict(json_schema_extra=_current_equipment_schema)

    schema_version: Literal["1.0.0", "1.1.0"] = JSON_SCHEMA_VERSION
    tag: Text
    rev: str
    equipment_type: EquipmentTypeField
    title: Text = Field(default_factory=Text)
    project: Text = Field(default_factory=Text)
    documents: list[DocumentRef] = Field(default_factory=list)
    revision: RevisionInfo = Field(default_factory=RevisionInfo)
    conventions: Conventions = Field(default_factory=Conventions)
    shell: Shell = Field(default_factory=Shell)
    bottom_head: Head = Field(default_factory=Head)
    top_head: Head = Field(default_factory=Head)
    support: Support = Field(default_factory=Support)
    package: Package | None = None
    nozzles: list[Nozzle] = Field(default_factory=list)
    weights: Weights = Field(default_factory=Weights)
    cog: CenterOfGravity = Field(default_factory=CenterOfGravity)
    design: Design = Field(default_factory=Design)
    platforms: list[Platform] = Field(default_factory=list)
    extraction: ExtractionMeta = Field(default_factory=ExtractionMeta)

    @property
    def tag_value(self) -> str:
        return str(self.tag.value)

    @property
    def etype(self) -> EquipmentType:
        return self.equipment_type.value or EquipmentType.OTHER

    def nozzle(self, mark: str) -> Nozzle | None:
        for n in self.nozzles:
            if n.key == mark:
                return n
        return None

    @model_validator(mode="after")
    def _unique_marks(self) -> "EquipmentModel":
        marks = [n.key for n in self.nozzles]
        dup = {m for m in marks if marks.count(m) > 1}
        if dup:
            raise ValueError(f"marcas de boquilla duplicadas: {sorted(dup)}")
        return self

    def _has_v1_1_metadata(self, *, include_empty: bool = False) -> bool:
        from .utilidades import flatten  # utilidades importa este módulo: se resuelve al llamar

        for field in flatten(self).values():
            if field.value_state is not None or field.inference is not None:
                return True
            if include_empty and {"value_state", "inference"} & field.model_fields_set:
                return True
            sources = (field.source, *field.also_in, *(conflict.source for conflict in field.conflicts))
            if any(source is not None and (source.refs or (include_empty and "refs" in source.model_fields_set))
                   for source in sources):
                return True
        return False

    @model_validator(mode="after")
    def _check_schema_version(self) -> "EquipmentModel":
        if self.schema_version not in (LEGACY_JSON_SCHEMA_VERSION, JSON_SCHEMA_VERSION):
            raise ValueError(f"schema_version no soportada: {self.schema_version}")
        if self.schema_version == LEGACY_JSON_SCHEMA_VERSION and self._has_v1_1_metadata(include_empty=True):
            raise ValueError("los metadatos del contrato 1.1.0 requieren schema_version 1.1.0")
        return self

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler):
        self._check_schema_version()
        return handler(self)

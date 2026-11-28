"""Esquema canónico de un equipo (JSON v1), plano, versionado y trazable.

Cada dato leído de un plano es un :class:`Traced`::

    valor · unidad · valor_SI · fuente {doc, página, cajas, ids de palabra}
    · confianza · método · estado {borrador, validado, corregido}
    · estado de la lectura · referencias tipadas · metadatos de inferencia

Los campos numéricos son subclases de :class:`Quantity` con su dimensión
física (``Length``, ``Mass``...). Al construirlos se comprueba que la unidad
corresponde a la dimensión y se calcula ``si_value``.

El modelo completo es :class:`EquipmentModel`. :func:`flatten` lo aplana a
rutas estables (``nozzles[N3].elevation``) que usan el diff, el scoreboard,
los validadores y la trazabilidad del IFC.

Viene de hack-tc03: ``ga2model/schema.py``, partido por bloques:

    trazabilidad  método, estado, cita al plano, inferencia y los campos ``Traced`` (Length, Mass…)
    dominio       enumeraciones de dominio y sus campos trazados
    bloques       carcasa, fondos, soporte, boquillas, diseño… y ``EquipmentModel``
    utilidades    rutas estables, JSON canónico, hash, valores SI y constructores cortos

Aquí se reexporta todo (también los nombres privados que usan otros módulos), para usarlo como el antiguo módulo: ``from vellum.core.contrato import esquema as S``.
"""
from .trazabilidad import (  # noqa: F401
    LEGACY_JSON_SCHEMA_VERSION, SCHEMA_VERSION, JSON_SCHEMA_VERSION, Method, Status, ValueState, _NO_VALUE_STATES,
    _INFERENCE_METHODS, DocType, Box, RefType, EvidenceRef, Source, Conflict, Inference, Traced, Quantity, Length,
    Mass, Pressure, Temperature, Angle, Volume, Density, Ratio, Text, Integer, Flag,
)
from .dominio import (  # noqa: F401
    EquipmentType, HeadType, HeadTypeField, SupportType, SupportTypeField, EquipmentTypeField, NozzleLocation,
    NozzleLocationField, NozzleDirection, NozzleDirectionField, ElevationDatum, ElevationDatumField,
    ProjectionReference, ProjectionReferenceField,
)
from .bloques import (  # noqa: F401
    _L, _Block, DocumentRef, RevisionInfo, Conventions, ShellSection, Shell, Head, Skirt, Saddles, Legs, Support,
    Package, Nozzle, Weights, CenterOfGravity, Design, Platform, ExtractionMeta, _current_equipment_schema,
    EquipmentModel,
)
from .utilidades import (  # noqa: F401
    ADMIN_PREFIXES, is_admin_path, _walk, flatten, _TOKEN_RE, _tokens, _step, get_path, set_path, element_key,
    canonical_json, to_v1, content_hash, si, mm, _kw, length, mass, pressure, temperature, angle, volume, text,
    integer, nps,
)

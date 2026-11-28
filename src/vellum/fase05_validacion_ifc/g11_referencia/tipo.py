"""¿Qué trae un IFC de referencia? Se mira antes de comparar (G11).

Muchas referencias de cliente salen de Tekla u otro programa de estructuras y solo traen la estructura metálica que
rodea al equipo (plataformas, escaleras, pilares, tornillería), sin el recipiente. Comparar nuestra envolvente contra
esas piezas da cifras sin sentido (IoU ~0, TL-TL de millones de %), así que G11 las marca como referencia
incompatible en lugar de suspender el IFC.

La decisión se toma por la clase IFC de cada producto con geometría, sin teselar: es rápida aunque el fichero traiga
miles de piezas. Si la referencia mezcla estructura y equipo, la estructura se quita antes de comparar.

Viene de hack-tc03: ``ga2model/compare/reference_kind.py``.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import ifcopenshell

from ..lectura import ElementMesh, open_ifc


# IfcDiscreteAccessory no entra: nuestros IFC y los de muestra lo usan para soportes y cunas del propio equipo.
STRUCTURAL_CLASSES: frozenset[str] = frozenset({
    "IfcBeam", "IfcBeamStandardCase", "IfcColumn", "IfcColumnStandardCase", "IfcMember", "IfcMemberStandardCase",
    "IfcPlate", "IfcPlateStandardCase", "IfcMechanicalFastener", "IfcFastener",
    "IfcRailing", "IfcStair", "IfcStairFlight", "IfcRamp", "IfcRampFlight", "IfcSlab", "IfcSlabStandardCase",
    "IfcFooting", "IfcPile", "IfcReinforcingBar", "IfcReinforcingMesh", "IfcTendon",
})
# Geometría que no es ni equipo ni estructura: no decide nada.
NEUTRAL_CLASSES: frozenset[str] = frozenset({
    "IfcGrid", "IfcAnnotation", "IfcSpace", "IfcOpeningElement", "IfcVirtualElement", "IfcSite", "IfcBuilding",
    "IfcBuildingStorey", "IfcPort", "IfcDistributionPort",
})

STRUCTURE_ONLY = "STRUCTURE_ONLY"
EQUIPMENT = "EQUIPMENT"
EMPTY = "EMPTY"


@dataclass
class ReferenceKind:
    kind: str  # STRUCTURE_ONLY | EQUIPMENT | EMPTY
    classes: Counter = field(default_factory=Counter)

    @property
    def structural(self) -> int:
        return sum(n for c, n in self.classes.items() if c in STRUCTURAL_CLASSES)

    def summary(self, top: int = 6) -> str:
        return ", ".join(f"{c} {n}" for c, n in self.classes.most_common(top))


def classify_reference(source: str | Path | ifcopenshell.file) -> ReferenceKind:
    """Clasifica la referencia por las clases de sus productos con geometría."""
    ifc = open_ifc(source)
    classes = Counter(p.is_a() for p in ifc.by_type("IfcProduct") if getattr(p, "Representation", None) is not None)
    return ReferenceKind(_kind(classes), classes)


def _kind(classes: Counter) -> str:
    relevant = {c: n for c, n in classes.items() if c not in NEUTRAL_CLASSES}
    if not relevant:
        return EMPTY
    if all(c in STRUCTURAL_CLASSES for c in relevant):
        return STRUCTURE_ONLY
    return EQUIPMENT


def without_structure(meshes: list[ElementMesh]) -> list[ElementMesh]:
    """Quita de una referencia mixta las piezas de estructura y las neutras."""
    return [m for m in meshes if m.ifc_class not in STRUCTURAL_CLASSES and m.ifc_class not in NEUTRAL_CLASSES]

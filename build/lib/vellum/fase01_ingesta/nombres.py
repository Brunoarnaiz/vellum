"""Lo que dice el nombre del fichero: TAG, tipo, revisión. Es solo una pista: la clasificación lo contrasta con el contenido.

También los identificadores estables (uuid5 en un espacio fijo): el de un documento sale de su clave en el bucket
documents, el de un plano de su TAG y su tipo, y el de un equipo de su TAG.

Viene de hack-tc03: ``ingest/naming.py``. Allí el doc_id salía de la ruta del Volume de Databricks; aquí, de la clave
de Storage, así que un mismo fichero tiene otro doc_id que en hack-tc03.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

_NS = uuid.UUID("6f6c0d3e-3c55-4b3e-9a51-2a2d6a0f7c11")  # espacio fijo: los ids son estables entre ejecuciones

PREFIX_TYPES = {"GAD": "GA", "HDM": "DATASHEET", "VESOR": "ORIENTATION", "ESTRUCTURA": "STRUCTURE"}
EXT_TYPES = {"ifc": "REFERENCE_MODEL", "ifczip": "REFERENCE_MODEL"}   # .ifcZIP: el IFC comprimido del estándar

# GAD_<TAG>[_revN]  ·  HDM_<TAG>[_revN]  ·  VESOR_<TAG>  ·  ESTRUCTURA_<TAG>
_STANDARD = re.compile(r"^(?P<prefix>GAD|HDM|VESOR|ESTRUCTURA)_(?P<tag>.+?)(?:_(?P<rev>rev\d+))?$", re.IGNORECASE)
# <TAG>.ifc o <TAG>.ifcZIP (modelo de referencia)
_IFC = re.compile(r"^(?P<tag>[A-Z0-9][A-Z0-9-]*[A-Z0-9])$", re.IGNORECASE)
# Nombres de mecánicos: BOMBA-GA1-Rev1, COMPRESOR-GA2-Rev0
_LEGACY = re.compile(r"^(?P<tag>.+?)[-_](?P<rev>rev\d+)$", re.IGNORECASE)


def doc_id_for(storage_path: str) -> str:
    """doc_id de un fichero por su clave en el bucket documents (datos_reto/…, uploads/…)."""
    return str(uuid.uuid5(_NS, "document:" + storage_path))


def doc_family_id_for(tag: str | None, doc_type: str | None, doc_id: str) -> str:
    """Identificador del plano: el mismo para todas las revisiones de un equipo y tipo. Sin TAG, cada documento es su familia."""
    if not tag:
        return str(uuid.uuid5(_NS, "family:document:" + doc_id))
    return str(uuid.uuid5(_NS, f"family:{tag.upper()}|{(doc_type or 'OTHER').upper()}"))


def equipment_id_for(tag: str) -> str:
    return str(uuid.uuid5(_NS, "equipment:" + tag.upper()))


@dataclass(frozen=True)
class NameInfo:
    tag: str | None
    doc_type_hint: str
    rev: int | None
    rev_label: str | None
    naming_pattern: str      # STANDARD · LEGACY · UNKNOWN


def parse_name(file_name: str) -> NameInfo:
    stem, _, ext = file_name.rpartition(".")
    ext = ext.lower()
    if not stem:
        stem, ext = file_name, ""

    def rev_of(label: str | None) -> int | None:
        return int(re.sub(r"\D", "", label)) if label else None

    if ext in EXT_TYPES:
        m = _IFC.match(stem)
        return NameInfo(m.group("tag").upper() if m else None, EXT_TYPES[ext], None, None, "STANDARD" if m else "UNKNOWN")
    if ext != "pdf":
        return NameInfo(None, "OTHER", None, None, "UNKNOWN")
    m = _STANDARD.match(stem)
    if m:
        return NameInfo(m.group("tag").upper(), PREFIX_TYPES[m.group("prefix").upper()],
                        rev_of(m.group("rev")), m.group("rev"), "STANDARD")
    m = _LEGACY.match(stem)
    if m:
        # Sin convención: el "TAG" es el nombre sin la revisión (COMPRESOR-GA1 y COMPRESOR-GA2 son equipos distintos)
        tag = m.group("tag").upper()
        hint = "GA" if re.search(r"(^|[-_])GA\d*($|[-_])", tag) else "OTHER"
        return NameInfo(tag, hint, rev_of(m.group("rev")), m.group("rev"), "LEGACY")
    return NameInfo(None, "OTHER", None, None, "UNKNOWN")

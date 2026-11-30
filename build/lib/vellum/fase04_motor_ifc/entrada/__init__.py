"""Carga del JSON definitivo como modelo del equipo, listo para modelar.

    carga       capa B (o EquipmentModel 1.x) → EquipmentModel y plantilla IFC
    enriquecer  completa clase, soporte, norma y plantilla con equipment y processing_profiles
    versiones   lee una versión de validated_extractions o modified_extractions comprobando su hash

Viene de hack-tc03: la parte de carga de ``ga2model/ifc/tables.py``, la comprobación de ``ga2model/ifc_jobs.py`` y la
lectura de ``ga2model/ifc/queue_worker.py`` (sin la cola).
"""

from .carga import (  # noqa: F401
    extraction_row_to_equipment, extraction_row_to_equipment_with_template, load_equipment_payload,
)
from .enriquecer import enrich_equipment_from_bronze  # noqa: F401
from .versiones import (  # noqa: F401
    SOURCE_TABLES, JobError, Version, checked_payload, contract_hash_fn, leer_metadatos, leer_version,
)

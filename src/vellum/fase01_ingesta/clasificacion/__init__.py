"""Paso 2 de la fase 01 · clasificar y enrutar cada equipo (TAG).

Para cada equipo cruza cuatro tipos de fuente y deja una propuesta por etiqueta y fuente en classifications:

- FILENAME / TAG / FOLDER: la pista del nombre del fichero, la letra central del TAG (C = columna, T = tanque) y la
  carpeta de origen. Nunca son decisivas solas.
- TEXT_RULES: palabras clave sobre el texto legible de silver (fragmentos, títulos de zona y tablas).
- LLM (opcional, solo si se pide): Claude Haiku lee un resumen de la evidencia y la vista general del GA y propone
  las etiquetas citando el texto. Si la cita no está en la evidencia, su confianza se recorta.
- HUMAN: lo que confirma o corrige una persona (comando review). Siempre gana.

La decisión vota por etiqueta: las propuestas que coinciden suman confianza y las que discrepan restan. Con la familia
y la clase se elige el perfil del catálogo processing_profiles. El equipo queda AUTO_OK si las fuentes coinciden
(ninguna discrepa con confianza ≥ 0,5 en familia, clase o soporte), la confianza de familia y clase es ≥ 0,8 y el
perfil no es el de reserva. Si no, NEEDS_REVIEW.

Viene de hack-tc03: ``ingest/classify.py``, partido por responsabilidades:

    modelo     vocabulario, umbrales, DocEvidence, Line y Proposal
    reglas     reglas de texto (equipo) y de documento (tipo, plantilla, TAG)
    llm        clasificación con Claude, miniatura y verificación de citas
    decision   voto por etiqueta, perfil, revisión humana y classify_tag
    evidencia  lectura de la evidencia, los equipos y los perfiles desde el almacén
"""

from .modelo import (  # noqa: F401
    AGREE_LABELS, AUTO_OK_MIN, CLASS_FAMILY, CLASSIFIER_VERSION, DIGEST_MAX_CHARS, DISSENT_MIN,
    EQUIPMENT_COLUMN, EQUIPMENT_LABELS, HUMAN_STATUSES, LLM_CONF_CAP, LLM_PROMPT_VERSION, LLM_UNVERIFIED_CAP,
    PROFILE_LABELS, THUMB_MAX_PX, VOCAB, DocEvidence, Line, norm, Proposal,
)
from .reglas import (  # noqa: F401
    COLUMN_SERVICE, DOC_WEIGHT, E, FAMILY_FROM_FOLDER, RULES, SUPPORT_NOISE, SUPPORT_WORDS, TAG_LETTER_CLASS,
    TAG_LETTER_FAMILY, TITLE, VESSEL_WORDS, W, layout_family, Rule, rules_document, rules_equipment, tag_letter,
    tag_source_of,
)
from .llm import (  # noqa: F401
    DIGEST_WORDS, LLM_FIELDS, LLM_KEYS, LLM_SYSTEM, LLM_TOOL, build_digest, llm_item, LlmClassifier,
    pick_thumbnail_page, thumbnail,
)
from .decision import (  # noqa: F401
    apply_review, classify_tag, decide_documents, decide_equipment, decide_label, LabelDecision, pick_profile,
    TagResult,
)
from .evidencia import (  # noqa: F401
    DOC_COLS, EQUIPMENT_COLS, equipment_from_row, load_equipment, load_evidence, load_profiles, parse_ts,
)

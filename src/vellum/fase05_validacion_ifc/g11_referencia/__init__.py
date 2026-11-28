"""G11 · Comparación con el IFC de referencia del equipo, cuando lo hay y es comparable.

    referencia  busca el IFC de referencia del equipo en documents (REFERENCE_MODEL) y lo baja
    tipo        ¿la referencia trae el equipo o solo estructura metálica?
    modelos     estructuras del comparador por malla
    recuperar   parámetros recuperados de cualquier malla de equipo
    comparar    comparación, diagnóstico y nota de fidelidad
    evaluacion  la fila de reference_comparisons y el resultado del control

Viene de hack-tc03: ``ga2model/compare/mesh_compare.py`` (partido), ``reference_kind.py`` y ``_evaluate_reference``
de ``ga2model/ifc/tables.py``.
"""

from .comparar import chamfer, compare, fidelity_score, match_nozzles, voxel_iou  # noqa: F401
from .evaluacion import MAX_REF_NOZZLES, _evaluate_reference, evaluate_reference  # noqa: F401
from .modelos import (  # noqa: F401
    AXES, Comparison, NozzleMatch, ParamError, Part, Recovered, RecoveredNozzle, ShellRun,
)
from .recuperar import recover  # noqa: F401
from .referencia import buscar_referencia, documento_referencia  # noqa: F401
from .tipo import (  # noqa: F401
    EMPTY, EQUIPMENT, NEUTRAL_CLASSES, STRUCTURAL_CLASSES, STRUCTURE_ONLY, ReferenceKind, classify_reference,
    without_structure,
)

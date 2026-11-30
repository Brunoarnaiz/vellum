"""Delta rev1 → rev2: diff semántico con tolerancias y causa raíz, diff IFC↔IFC, resumen de impacto, BCF y la fila de
``revision_diffs``.

    semantica      diff semántico entre dos EquipmentModel (tolerancias.yaml) y diff IFC↔IFC por GlobalId
    ifc_completo   diff IFC↔IFC con IfcDiff, geometría incluida (extra ``delta``)
    impacto        resumen ejecutivo: disciplinas, horas y coste estimados (reglas_impacto.yaml)
    bcf            incidencias BCF 2.1, una por cambio, con su cámara (el ``Assembly`` llega de la fase 04)
    revision       delta_revision (el delta que va al IFC), comparar y guardar_delta (resumen, IFC↔IFC, BCF,
                   informes y fila de revision_diffs)

Viene de hack-tc03: ``ga2model/diff/``, ``ga2model/impact/`` y la parte de revisiones de
``compile_and_inspect_bundle``. El banco sintético de revisiones (``ga2model/synth/``) no está migrado: no está en el
camino al IFC y usa los validadores de la fase 03. Las muestras (``samples.py``) son ``core.contrato.muestras``.
"""
from vellum.fase06_revision.delta.bcf import write_bcf  # noqa: F401
from vellum.fase06_revision.delta.impacto import (  # noqa: F401
    ExecutiveSummary, Rules, portfolio, project_projection, summarize,
)
from vellum.fase06_revision.delta.revision import (  # noqa: F401
    DeltaRevision, comparar, delta_revision, guardar_delta,
)
from vellum.fase06_revision.delta.semantica import Change, RevisionDelta, Tolerances, diff, diff_ifc  # noqa: F401

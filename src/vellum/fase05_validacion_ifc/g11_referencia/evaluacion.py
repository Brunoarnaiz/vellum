"""G11 · Comparación con el IFC de referencia del equipo, cuando lo hay y es comparable.

Devuelve la fila de ``reference_comparisons`` y el resultado del control con su motivo:

* sin referencia → ``SKIPPED_REFERENCE_UNAVAILABLE`` / ``NO_REFERENCE_IFC`` (no bloquea la publicación);
* referencia solo de estructura, vacía, sin recipiente ni boquillas o ilegible boquilla a boquilla →
  ``REFERENCE_INCOMPATIBLE`` con resultado ``PASS`` (no mide el modelo, así que no lo retiene);
* referencia comparable → ``PASS`` o ``FAIL`` según la nota de fidelidad (``min_score``, 60 por defecto);
* fichero que no existe o no se puede leer → ``REFERENCE_UNREADABLE`` con resultado ``REVIEW_REQUIRED`` (bloquea).

Viene de hack-tc03: ``_evaluate_reference`` y ``MAX_REF_NOZZLES`` de ``ga2model/ifc/tables.py``.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..lectura import ElementMesh, iter_meshes
from .comparar import compare as compare_meshes
from .recuperar import recover
from .tipo import STRUCTURE_ONLY, classify_reference, without_structure

# Más boquillas que esto (o que el triple de las del modelo) en un IFC de referencia no son boquillas: el comparador
# está leyendo internos o piezas sueltas y su nota no sirve para G11 (ver _evaluate_reference).
MAX_REF_NOZZLES = 80


def _evaluate_reference(
    ours_meshes: list[ElementMesh] | Path,
    artifact_id: str,
    reference_ifc: str | Path | None,
    compared_at: str,
    min_score: float = 60.0,
) -> tuple[dict[str, Any], str, str]:
    if reference_ifc is None:
        return (
            {
                "artifact_id": artifact_id,
                "reference_uri": None,
                "status": "SKIPPED_REFERENCE_UNAVAILABLE",
                "metrics": {},
                "notes": "Sin IFC de referencia para este equipo/revisión",
                "compared_at": compared_at,
            },
            "SKIPPED_REFERENCE_UNAVAILABLE",
            "NO_REFERENCE_IFC",
        )
    ref_path = Path(reference_ifc)
    if not ref_path.exists():
        return (
            {
                "artifact_id": artifact_id,
                "reference_uri": str(ref_path),
                "status": "REFERENCE_UNREADABLE",
                "metrics": {},
                "notes": f"Fichero de referencia no encontrado: {ref_path}",
                "compared_at": compared_at,
            },
            "REVIEW_REQUIRED",
            "REFERENCE_NOT_FOUND",
        )
    try:
        kind = classify_reference(ref_path)
        if kind.kind == STRUCTURE_ONLY:
            # Referencia de estructura (Tekla…) sin recipiente: comparar contra plataformas da cifras sin sentido.
            return (
                {
                    "artifact_id": artifact_id,
                    "reference_uri": str(ref_path),
                    "status": "REFERENCE_INCOMPATIBLE",
                    "metrics": {"structural_elements": float(kind.structural)},
                    "notes": f"Referencia solo de estructura metálica, sin recipiente ({kind.summary()})",
                    "compared_at": compared_at,
                },
                "PASS",
                "REFERENCE_STRUCTURE_ONLY",
            )
        ref_meshes = without_structure(iter_meshes(ref_path))
        if not ref_meshes:
            return (
                {
                    "artifact_id": artifact_id,
                    "reference_uri": str(ref_path),
                    "status": "REFERENCE_INCOMPATIBLE",
                    "metrics": {},
                    "notes": "El IFC de referencia no contiene mallas procesables de equipo",
                    "compared_at": compared_at,
                },
                "PASS",
                "REFERENCE_EMPTY_INCOMPATIBLE",
            )
        rec = recover(ref_meshes)
        if rec.shell_diameter is None and not rec.nozzles:
            return (
                {
                    "artifact_id": artifact_id,
                    "reference_uri": str(ref_path),
                    "status": "REFERENCE_INCOMPATIBLE",
                    "metrics": {},
                    "notes": "Referencia sin recipiente ni boquillas (p. ej. solo plataformas/estructura)",
                    "compared_at": compared_at,
                },
                "PASS",
                "REFERENCE_INCOMPATIBLE",
            )
        comp = compare_meshes(ours_meshes, ref_meshes, name=ref_path.stem)
        metrics: dict[str, float] = {"score": round(float(comp.score), 3)}
        if comp.chamfer_mean_mm is not None:
            metrics["chamfer_mean_mm"] = round(float(comp.chamfer_mean_mm), 3)
        if comp.hausdorff95_mm is not None:
            metrics["hausdorff95_mm"] = round(float(comp.hausdorff95_mm), 3)
        if comp.iou is not None:
            metrics["iou"] = round(float(comp.iou), 4)
        for p in comp.params:
            if p.error_mm is not None:
                key = p.name.lower().replace(" ", "_").replace("/", "_") + "_err_mm"
                metrics[key] = round(float(p.error_mm), 3)
        if comp.nozzle_matches:
            metrics["nozzle_pos_mean_mm"] = round(
                float(sum(m.position_error_mm for m in comp.nozzle_matches) / len(comp.nozzle_matches)), 3
            )
        metrics["nozzle_recall"] = round(float(comp.nozzle_recall), 4)
        passed = comp.score >= min_score
        ref_nozzles = len(rec.nozzles)
        ours_nozzles = len(getattr(getattr(comp, "ours", None), "nozzles", None) or [])
        if not passed and ref_nozzles > max(MAX_REF_NOZZLES, 3 * ours_nozzles):
            # La referencia no se deja leer boquilla a boquilla (BF-C-0003: 1909 proxies → 245 «boquillas», muchas
            # bajo la base): la nota cae por la lectura de la referencia, no por el modelo. Se guarda con sus cifras
            # como incompatible y G11 no bloquea la publicación, igual que una referencia de solo estructura.
            metrics["ref_nozzles_read"] = float(ref_nozzles)
            return (
                {
                    "artifact_id": artifact_id,
                    "reference_uri": str(ref_path),
                    "status": "REFERENCE_INCOMPATIBLE",
                    "metrics": metrics,
                    "notes": "; ".join([
                        f"Referencia ilegible boquilla a boquilla: el comparador lee {ref_nozzles} boquillas "
                        f"(nuestro modelo {ours_nozzles}; máximo creíble {max(MAX_REF_NOZZLES, 3 * ours_nozzles)}), "
                        f"así que la nota {metrics['score']} no mide el modelo",
                        *comp.diagnosis,
                    ]),
                    "compared_at": compared_at,
                },
                "PASS",
                "REFERENCE_NOZZLES_UNREADABLE",
            )
        status = "PASS" if passed else "FAIL"
        return (
            {
                "artifact_id": artifact_id,
                "reference_uri": str(ref_path),
                "status": status,
                "metrics": metrics,
                "notes": "; ".join(comp.diagnosis) or "Comparación frente a referencia completada",
                "compared_at": compared_at,
            },
            "PASS" if passed else "FAIL",
            "REFERENCE_MATCH" if passed else "REFERENCE_MISMATCH",
        )
    except Exception as exc:
        return (
            {
                "artifact_id": artifact_id,
                "reference_uri": str(ref_path),
                "status": "REFERENCE_UNREADABLE",
                "metrics": {},
                "notes": f"Error leyendo referencia: {exc!r}",
                "compared_at": compared_at,
            },
            "REVIEW_REQUIRED",
            "REFERENCE_UNREADABLE",
        )


evaluate_reference = _evaluate_reference

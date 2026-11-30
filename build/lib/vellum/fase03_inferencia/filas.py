"""Del resultado del resolutor a la fila de validated_extractions.

* ``validated_extraction_row``: 1 fila de ``validated_extractions`` (el JSON definitivo, versión 0) con los recuentos
  por origen (``n_fields_rules`` = campos INFERENCE, ``n_fields_judge`` = campos JUDGE).
* La fila de ``extracted_fields`` de esa versión sale de ``vellum.core.contrato.capas.desglose.extracted_fields_row``
  (la comparte la fase 04 para las versiones que no tengan fila).

Viene de hack-tc03: ``ga2model/resolve/rows.py`` (el desglose se movió a core).
"""
from __future__ import annotations

import uuid
from typing import Any

from vellum.core.contrato.capas import all_params
from vellum.core.contrato.capas.desglose import counts, model_required_missing


def overall_confidence(model: dict) -> float:
    """Media de confianza de los parámetros geométricos (los atributos no mueven el IFC)."""
    vals = [float(p.get("conf", 0)) for cid, _k, p in all_params(model) if not cid.startswith("attributes")]
    return round(sum(vals) / len(vals), 3) if vals else 0.0


def validated_extraction_row(result: Any, *, extraction_id: str, equipment_id: str | None, created_at: Any,
                             required_fields: list[str] | None = None, judge_model: str | None = None,
                             validated_extraction_id: str | None = None) -> dict:
    """1 fila de validated_extractions a partir de un ResolveResult."""
    m = result.model
    vid = validated_extraction_id or str(uuid.uuid5(uuid.NAMESPACE_URL, f"vx|{extraction_id}|{result.model_sha256}"))
    c = counts(m)
    return {"validated_extraction_id": vid, "extraction_id": extraction_id, "equipment_id": equipment_id,
            "tag": m["equipment"]["tag"], "rev": m["equipment"]["rev"], "profile_id": m["equipment"]["profile_id"],
            "inference_version": m["inputs"]["resolver_version"], "model": judge_model,
            "schema_version": m["schema"], "payload": m, "json_sha256": result.model_sha256,
            "n_fields": sum(c.values()), "n_fields_changed": c["INFERENCE"] + c["JUDGE"],
            "n_fields_rules": c["INFERENCE"], "n_fields_judge": c["JUDGE"],
            "n_required_missing": len(model_required_missing(m, required_fields)) if required_fields else 0,
            "overall_confidence": overall_confidence(m), "status": "VALIDATED",
            "review_status": getattr(result, "review_status", None),
            "n_open_questions": len(getattr(result, "questions", []) or []), "created_at": created_at}

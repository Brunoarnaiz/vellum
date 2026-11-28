"""Capa A (JSON crudo del extractor) · obligatorios del perfil sobre las lecturas.

Es el n_required_missing de extractions: si faltan muchos, el equipo vuelve a clasificación. El desglose
de extracted_fields ya no sale de aquí, sino del JSON definitivo (vellum.core.contrato.capas.desglose).
"""

from __future__ import annotations

from collections import defaultdict

# HOLD y TBD cuentan como presentes (fase 01). NOT_APPLICABLE cumple: el equipo no lo tiene. NOT_OBSERVED no cumple.
PRESENT_STATES = {"VALUE", "HOLD", "TBD", "NOT_APPLICABLE"}


def field_path(r: dict) -> str:
    """Ruta estable de una lectura: NOZZLE:N3.elevation."""
    return f"{r['entity']}:{r['key']}.{r['field']}"


def required_missing(doc: dict, required: list[str]) -> list[str]:
    """required_fields de processing_profiles sobre las lecturas (vocabulario de la 0103):
    ENTIDAD.campo en alguna entidad; ENTIDAD:minN con N entidades distintas que tengan todos sus ENTIDAD.campo.
    SUPPORT.height se cumple con SUPPORT.axis_height (altura del eje sobre las silletas, horizontales) o con
    SUPPORT.elevation_base (cota de la base del soporte: con la TL inferior da la altura)."""
    present: dict[tuple[str, str], set[str]] = defaultdict(set)
    for r in doc["readings"]:
        if r["state"] in PRESENT_STATES:
            present[(r["entity"], r["field"])].add(r["key"])
    present[("SUPPORT", "height")] |= present[("SUPPORT", "axis_height")] | present[("SUPPORT", "elevation_base")]
    mins = {q.split(":")[0]: int(q.split(":min")[1]) for q in required if ":min" in q}
    out = []
    for q in required:
        if ":min" in q:
            et = q.split(":")[0]
            names = [x.split(".", 1)[1] for x in required if x.startswith(et + ".")]
            keys = set.intersection(*(present[(et, n)] for n in names)) if names else \
                {r["key"] for r in doc["readings"] if r["entity"] == et}
            if len(keys) < mins[et]:
                out.append(f"{q} (hay {len(keys)})")
        elif "." in q:
            et, fn = q.split(".", 1)
            if et not in mins and not present[(et, fn)]:
                out.append(q)
    return out

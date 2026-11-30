"""Del JSON definitivo (capa B) a sus tablas:

* extracted_fields: 1 fila = una versión del JSON desglosada (``extracted_fields_row``); su columna ``fields``
  lleva un elemento por parámetro (``fields``, que parte de ``to_extracted_fields``) con su origen (EXTRACTOR,
  INFERENCE, JUDGE o ENGINEER) y la evidencia de la lectura de la capa A de la que sale.
* modified_extractions: los cambios del ingeniero (asistente). `apply_modification` los aplica de forma
  determinista: el parámetro pasa a b = HUMAN, cita su cambio (chg:<change_id>) y guarda el valor anterior en alt.
* n_required_missing de validated_extractions: los required_fields del perfil sobre el JSON definitivo.

Rutas de los campos (field_path): `TIPO:CLAVE.param` (NOZZLE:N3.s), `TIPO:CLAVE.kind` (el tipo de la pieza),
`frame.world.z` y `attributes.<grupo>.<nombre>` (attributes.design.design_pressure).
"""

from __future__ import annotations

import copy
import json
import uuid
from typing import Any

from vellum.core.contrato.capas import all_params, model_sha256, validate_model

EXTRACTED_FIELDS_COLUMNS = [
    "field_id", "validated_extraction_id", "modification_id", "tag", "rev", "field_path", "entity_type", "entity_key",
    "field_name", "value_num", "value_text", "value_state", "value_origin", "unit", "datum_ref", "raw_text", "method",
    "source_doc_id", "source_page_id", "source_bbox_pt", "source_ref", "source_ref_type", "confidence_raw",
    "confidence", "validation_status", "validation_note", "created_at", "updated_at",
]
MODIFIED_EXTRACTIONS_COLUMNS = [
    "change_id", "modification_id", "validated_extraction_id", "base_modification_id", "tag", "rev", "field_path",
    "entity_key", "field_name", "change_type", "value_before", "value_after", "unit", "instruction",
    "chatbot_session_id", "chatbot_model", "modified_by", "modified_at", "payload", "json_sha256",
]
ORIGIN = {"READ": "EXTRACTOR", "RECONCILED": "EXTRACTOR", "HUMAN": "ENGINEER", "DERIVED": "INFERENCE",
          "STANDARD": "INFERENCE", "INFERRED": "INFERENCE", "DEFAULT": "INFERENCE"}
_DEG = {"theta", "theta_start", "theta_end", "theta_first", "azimuth", "contact_angle"}
_NO_UNIT = {"rating_class", "count", "anchor_count", "dir_x", "dir_y", "dir_z", "slope"}
_STATUS = {"CONFLICT": "CONFLICT", "VALIDATION_ERROR": "ERROR"}


def _unit(name: str, p: dict) -> str | None:
    if "u" in p:
        return p["u"] or None
    if not isinstance(p.get("v"), (int, float)) or isinstance(p.get("v"), bool) or name in _NO_UNIT:
        return None
    return "deg" if name in _DEG else "in" if name == "nps" else "mm"


def _entity(cid: str) -> tuple[str, str]:
    if cid == "frame":
        return "FRAME", "WORLD"
    if cid.startswith("attributes."):
        g = cid.split(".", 1)[1]
        return ("WEIGHT", "WEIGHT") if g == "weights" else ("DESIGN_DATA", g.upper())
    t, k = cid.split(":", 1)
    return t, k


def _path(cid: str, name: str) -> str:
    return f"frame.world.{name}" if cid == "frame" else f"{cid}.{name}"


def param_at(model: dict, field_path: str) -> tuple[dict, str]:
    """(contenedor, nombre) del parámetro de una ruta. Para ADD el nombre puede no existir aún."""
    if field_path.startswith("frame.world."):
        return model["frame"]["world"], field_path.rsplit(".", 1)[1]
    if field_path.startswith("attributes."):
        _, group, name = field_path.split(".", 2)
        return model["attributes"].setdefault(group, {}), name
    cid, name = field_path.rsplit(".", 1)
    comp = next((c for c in model["components"] if c["id"] == cid), None)
    if comp is None:
        raise KeyError(f"{field_path}: no existe el componente {cid}")
    return comp["params"], name


def _evidence(p: dict, readings: dict[str, dict], idx: dict[str, dict], depth: int = 0) -> tuple[dict | None, dict | None]:
    """(lectura, evidencia directa) de la que sale un parámetro, siguiendo src hasta 3 saltos."""
    for s in p.get("src", []):
        if s.startswith("r:") and s in readings:
            return readings[s], None
    if p.get("ev"):
        return None, p["ev"]
    if depth < 3:
        for s in p.get("src", []):
            if s in idx:
                r, ev = _evidence(idx[s], readings, idx, depth + 1)
                if r or ev:
                    return r, ev
    return None, None


def to_extracted_fields(model: dict, readings: dict | None, validated_extraction_id: str, created_at: Any,
                        modification_ids: dict[str, str] | None = None) -> list[dict]:
    """Desglose del JSON definitivo vigente en filas de extracted_fields (una por parámetro y una por el tipo
    de cada pieza). modification_ids: change_id → modification_id (para marcar los campos cambiados)."""
    from vellum.core.contrato.capas import params_index
    rd = {r["rid"]: r for r in (readings or {}).get("readings", [])}
    idx = params_index(model)
    issues: dict[tuple[str, str | None], list[dict]] = {}
    for i in model["issues"]:
        issues.setdefault((i.get("component"), i.get("param")), []).append(i)
    rows = []
    tag, rev = model["equipment"]["tag"], model["equipment"]["rev"]

    def row(cid: str, name: str, p: dict, value: Any = None):
        et, ek = _entity(cid)
        v = p["v"] if value is None else value
        r, ev = _evidence(p, rd, idx)
        found = issues.get((cid, name), []) + ([] if name != "kind" else issues.get((cid, None), []))
        if cid == "frame":
            found += issues.get(("frame", "world"), [])
        status = "OK"
        for i in found:
            status = _STATUS.get(i["code"], "WARNING") if status in ("OK", "WARNING") else status
        if p.get("data_alert") and status == "OK":
            status = "WARNING"
        mod = None
        for s in p.get("src", []):
            if s.startswith("chg:") and modification_ids:
                mod = modification_ids.get(s[4:])
        src = r or ev or {}
        b = src.get("bbox")
        path = _path(cid, name)
        method = src.get("method") or ("HUMAN" if p["b"] == "HUMAN" else "DEFAULT_NORMA")
        rows.append({
            "field_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{validated_extraction_id}|{path}")),
            "validated_extraction_id": validated_extraction_id, "modification_id": mod, "tag": tag, "rev": rev,
            "field_path": path, "entity_type": et, "entity_key": ek, "field_name": name,
            "value_num": float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None,
            "value_text": v if isinstance(v, str) else None,
            "value_state": p.get("drawing_state") or "VALUE", "value_origin": ORIGIN[p["b"]], "unit": _unit(name, p),
            "datum_ref": (r or {}).get("datum"), "raw_text": src.get("raw") if not p.get("raw") else p["raw"],
            "method": method, "source_doc_id": src.get("doc_id"), "source_page_id": src.get("page_id"),
            "source_bbox_pt": {"x0": b[0], "y0": b[1], "x1": b[2], "y1": b[3]} if b else None,
            "source_ref": src.get("ref"), "source_ref_type": src.get("ref_type"),
            "confidence_raw": (r or {}).get("conf"), "confidence": p.get("conf"),
            "validation_status": status,
            "validation_note": " · ".join(i["message"] for i in found) or
                               ("Dato no garantizado (no viene de la ruta A)" if p.get("data_alert") else None),
            "created_at": created_at, "updated_at": created_at,
        })

    for c in model["components"]:
        row(c["id"], "kind", {**(c.get("evidence") or {"b": "DEFAULT"}), "v": c["kind"]})
        for k, p in c["params"].items():
            row(c["id"], k, p)
    for k, p in model["frame"]["world"].items():
        row("frame", k, p)
    for g, grp in model["attributes"].items():
        for k, p in grp.items():
            row(f"attributes.{g}", k, p)
    return rows


# ------------------------------------------------------------------ cambios del ingeniero
def apply_modification(model: dict, changes: list[dict], *, modification_id: str, validated_extraction_id: str,
                       instruction: str, modified_by: str, modified_at: str, chatbot_session_id: str | None = None,
                       chatbot_model: str | None = None, base_modification_id: str | None = None
                       ) -> tuple[dict, list[dict]]:
    """Aplica los cambios de una instrucción del ingeniero al JSON definitivo (sin tocar el original).

    changes: [{"field_path", "change_type": UPDATE|ADD|DELETE, "value_after", "ev"?}]. Devuelve el JSON nuevo
    (válido contra el contrato, o ValueError) y las filas de modified_extractions."""
    new = copy.deepcopy(model)
    applied = []
    for n, ch in enumerate(changes, 1):
        change_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{modification_id}|{n}|{ch['field_path']}"))
        box, name = param_at(new, ch["field_path"])
        before = copy.deepcopy(box.get(name))
        kind = ch["change_type"]
        if kind == "UPDATE" and before is None:
            raise ValueError(f"{ch['field_path']}: UPDATE de un campo que no existe (usa ADD)")
        if kind == "ADD" and before is not None:
            raise ValueError(f"{ch['field_path']}: ADD de un campo que ya existe (usa UPDATE)")
        if kind == "DELETE":
            box.pop(name, None)
        else:
            p = {"v": ch["value_after"], "b": "HUMAN", "src": [f"chg:{change_id}"], "conf": 1.0}
            if before is not None:
                p["alt"] = [{"v": before["v"], "src": before.get("src") or [f"chg:{change_id}"],
                             **({"conf": before["conf"]} if "conf" in before else {})}]
                if "u" in before:
                    p["u"] = before["u"]
                    p["raw"] = str(ch["value_after"])
            if ch.get("ev"):
                p["ev"] = ch["ev"]
            box[name] = p
        cid = ch["field_path"].rsplit(".", 1)[0] if not ch["field_path"].startswith("frame.") else "frame"
        new["issues"] = [i for i in new["issues"] if not (i.get("component") == cid and i.get("param") == name
                                                          and i["code"] in ("DEFAULT_USED", "HOLD", "TBD", "CONFLICT",
                                                                            "LOW_CONFIDENCE", "INFERRED"))]
        applied.append((change_id, ch, before, box.get(name)))
    errs = validate_model(new)
    if errs:
        raise ValueError("el cambio deja un JSON que no cumple el contrato: " + "; ".join(errs[:5]))
    sha = model_sha256(new)
    rows = []
    for change_id, ch, before, after in applied:
        cid, name = (ch["field_path"].rsplit(".", 1) if not ch["field_path"].startswith("frame.")
                     else ("frame", ch["field_path"].rsplit(".", 1)[1]))
        _, ek = _entity(cid)
        rows.append({
            "change_id": change_id, "modification_id": modification_id, "validated_extraction_id": validated_extraction_id,
            "base_modification_id": base_modification_id, "tag": new["equipment"]["tag"], "rev": new["equipment"]["rev"],
            "field_path": ch["field_path"], "entity_key": ek, "field_name": name, "change_type": ch["change_type"],
            "value_before": None if before is None else json.dumps(before["v"], ensure_ascii=False),
            "value_after": None if after is None else json.dumps(after["v"], ensure_ascii=False),
            "unit": _unit(name, after or before or {}), "instruction": instruction,
            "chatbot_session_id": chatbot_session_id, "chatbot_model": chatbot_model, "modified_by": modified_by,
            "modified_at": modified_at, "payload": new, "json_sha256": sha,
        })
    return new, rows


# ------------------------------------------------------------------ obligatorios del perfil sobre el definitivo
def _present(p: dict | None) -> bool:
    return p is not None and (p.get("b") != "DEFAULT" or p.get("drawing_state") in ("HOLD", "TBD"))


def model_required_missing(model: dict, required: list[str]) -> list[str]:
    """required_fields (0103) sobre el JSON definitivo: lo que sigue faltando es lo que solo tiene un valor por
    defecto. En horizontales, SUPPORT.height se cumple con la altura del eje sobre las silletas (axis_height)."""
    comps = model["components"]
    by = lambda t: [c for c in comps if c["type"] == t]  # noqa: E731
    known = lambda c: _present(c.get("evidence") or {"b": "READ"})  # noqa: E731

    def nozzle_ok(c, names):
        p = c["params"]
        checks = {"size": [p.get("nps")], "rating": [p.get("rating_class")],
                  "elevation": [p.get("s"), p.get("face_s"), p.get("z")],
                  "orientation": [p.get("theta"), p.get("dir_x")]}
        return all(any(_present(x) for x in checks.get(n, [None])) for n in names)

    single = {
        "EQUIPMENT.tag": bool(model["equipment"].get("tag")),
        "SHELL.inner_diameter": any(_present(c["params"].get("inner_diameter") or c["params"].get("inner_diameter_s0"))
                                    for c in by("SHELL")),
        "SHELL.tangent_length": bool(by("SHELL")) and all(_present(c["params"]["s0"]) and _present(c["params"]["s1"])
                                                          for c in by("SHELL")),
        "SUPPORT.type": any(known(c) for c in by("SUPPORT")),
        "SUPPORT.height": any(_present(c["params"].get("s_base")) or _present(c["params"].get("axis_height"))
                              or c["kind"] == "FLAT_BOTTOM" for c in by("SUPPORT")),
    }
    single["SHELL.height"] = single["SHELL.tangent_length"]
    mins = {q.split(":")[0]: int(q.split(":min")[1]) for q in required if ":min" in q}
    out = []
    for q in required:
        if ":min" in q:
            et = q.split(":")[0]
            names = [x.split(".", 1)[1] for x in required if x.startswith(et + ".")]
            if et == "NOZZLE":
                n = sum(nozzle_ok(c, names) for c in by("NOZZLE"))
            elif et == "HEAD":
                n = sum(known(c) for c in by("HEAD"))
            else:
                n = len(by(et))
            if n < mins[et]:
                out.append(f"{q} (hay {n})")
        elif q.split(".")[0] not in mins:
            if not single.get(q, False):
                out.append(q)
    return out


# ====================================================================== extracted_fields: una fila por versión
# Viene de hack-tc03: ``ga2model/resolve/rows.py``. Lo usan la fase 03 (la versión de la inferencia, con los
# veredictos del juez y las preguntas, que solo existen al resolver) y la fase 04 (las versiones que no tengan fila).
#
# Origen de cada campo (``value_origin``), para que el visor pinte quién tocó qué:
#   EXTRACTOR   tal cual lo leyó el determinista (b = READ; solo cambio de datum o de unidad)
#   INFERENCE   lo añadió o lo corrigió una regla determinista (RECONCILED, DERIVED, STANDARD, INFERRED o DEFAULT);
#               basis, grade y rule_id dicen cuál y con qué fuerza
#   JUDGE       el juez eligió otro candidato de los ya leídos (nunca escribe números nuevos)
#   ENGINEER    lo cambió un ingeniero con el asistente (b = HUMAN o src chg:…)
# judge_verdict (AGREE · DISAGREE · REVIEW) y judge_reason van en todos los campos que miró el juez, haya cambiado
# el valor o no: un AGREE sobre una inferencia es una segunda opinión que el visor puede mostrar.

FIELD_KEYS = ["field_path", "entity_type", "entity_key", "field_name", "value_num", "value_text", "value_state",
              "value_origin", "basis", "grade", "rule_id", "judge_verdict", "judge_reason", "unit", "datum_ref",
              "raw_text", "method", "source_doc_id", "source_page_id", "source_bbox_pt", "source_ref",
              "source_ref_type", "confidence_raw", "confidence", "validation_status", "validation_note",
              "question_id"]
COMPUTED_BASES = {"RECONCILED", "DERIVED", "STANDARD", "INFERRED", "DEFAULT"}


def _origin(p: dict) -> str:
    if p.get("b") == "HUMAN" or any(s.startswith("chg:") and not s.startswith("chg:rule-") for s in p.get("src", [])):
        return "ENGINEER"
    if (p.get("rule") or "").startswith("JUDGE."):
        return "JUDGE"
    if p.get("b") in COMPUTED_BASES:
        return "INFERENCE"
    return "EXTRACTOR"


def _params_by_path(model: dict) -> dict[str, dict]:
    out = {}
    for cid, k, p in all_params(model):
        out[f"{cid}.{k}"] = p
    for c in model["components"]:
        out[f"{c['id']}.kind"] = {**(c.get("evidence") or {"b": "DEFAULT"}), "v": c["kind"]}
    return out


def fields(model: dict, readings: dict | None, json_id: str, created_at: Any = None,
           modification_ids: dict[str, str] | None = None, verdicts: list[dict] | None = None,
           question_ids: dict[str, str] | None = None) -> list[dict]:
    """Elementos de ``extracted_fields.fields`` (0201 + 0302 + 0303). ``verdicts``: los del juez; ``question_ids``:
    ruta → pregunta abierta que la decide (review_questions)."""
    idx = _params_by_path(model)
    qids = question_ids or {}
    jv = {v["target"]: v for v in (verdicts or []) if v.get("evaluated", True)}
    out = []
    for r in to_extracted_fields(model, readings, json_id, created_at, modification_ids):
        p = idx.get(r["field_path"], {})
        j = jv.get(r["field_path"]) or {}
        item = {k: r.get(k) for k in FIELD_KEYS}
        item.update(value_origin=_origin(p), basis=p.get("b"), grade=p.get("grade"), rule_id=p.get("rule"),
                    judge_verdict=j.get("verdict"),
                    judge_reason=(j.get("reason") or "") + (f" [cita: {j['citation']}]" if j.get("citation") else "")
                    or None)
        if item["value_origin"] in ("INFERENCE", "JUDGE") and p.get("b") != "RECONCILED":
            # no se leyó: la evidencia que queda es la de sus entradas, no un texto literal de este campo
            item["raw_text"] = item["confidence_raw"] = None
        ev = p.get("ev")
        if ev:  # evidencia directa (celda o fragmento de silver, herencia): de ahí sale el valor (contrato, ev)
            b = ev.get("bbox")
            item.update(source_doc_id=ev.get("doc_id"), source_page_id=ev.get("page_id"),
                        source_bbox_pt={"x0": b[0], "y0": b[1], "x1": b[2], "y1": b[3]} if b else None,
                        source_ref=ev.get("ref"), source_ref_type=ev.get("ref_type"), raw_text=ev.get("raw"))
        if p.get("drawing_state"):
            item["value_state"] = p["drawing_state"]
            if item["validation_status"] == "OK":
                item["validation_status"] = "WARNING"
            item["validation_note"] = item["validation_note"] or                 f"{p['drawing_state']} en el plano: valor provisional, confirmar antes de aprobar"
        item["question_id"] = qids.get(r["field_path"])
        if j.get("verdict") in ("DISAGREE", "REVIEW") and item["validation_status"] == "OK":
            item["validation_status"] = "WARNING"
        out.append(item)
    return out


def extracted_fields_row(model: dict, readings: dict | None, *, json_id: str, source_table: str,
                         validated_extraction_id: str, equipment_id: str | None, created_at: Any,
                         modification_id: str | None = None,
                         modification_ids: dict[str, str] | None = None, verdicts: list[dict] | None = None,
                         question_ids: dict[str, str] | None = None) -> dict:
    """1 fila de extracted_fields: una versión del JSON desglosada (la de la inferencia o una modificación)."""
    if source_table not in ("VALIDATED", "MODIFIED"):
        raise ValueError("source_table: VALIDATED o MODIFIED")
    f = fields(model, readings, json_id, created_at, modification_ids, verdicts, question_ids)
    return {"json_id": json_id, "source_table": source_table, "validated_extraction_id": validated_extraction_id,
            "modification_id": modification_id, "equipment_id": equipment_id, "tag": model["equipment"]["tag"],
            "rev": model["equipment"]["rev"], "json_sha256": model_sha256(model), "n_fields": len(f),
            "created_at": created_at, "fields": f}


def counts(model: dict) -> dict[str, int]:
    """Cuántos campos puso cada quien (los mismos que desglosa extracted_fields)."""
    c = {"EXTRACTOR": 0, "INFERENCE": 0, "JUDGE": 0, "ENGINEER": 0}
    for f in fields(model, None, "count"):
        c[f["value_origin"]] += 1
    return c

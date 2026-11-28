"""Humano en el bucle sin frenar la tubería: triaje, preguntas mínimas y respuesta como versión nueva.

El IFC sale siempre. Después, para cada JSON definitivo:

1. **Triaje** (``triage``): sin preguntas que hacer, ``AUTO_APPROVED``; si no, ``NEEDS_REVIEW``. AUTO_APPROVED quiere
   decir «listo sin que nadie lo mire», no «verdad firmada»: las reglas solo aprenden de lo que aprueba una persona.
2. **Preguntas** (``build_questions``): primero, siempre, las de la forma del equipo (``critical_groups``: diámetro
   o TL-TL de la envolvente por defecto o inferidos con grado D, posiciones de boquilla por defecto), que no cuentan
   en el tope; después, como mucho ``MAX_ENGINEER`` para el ingeniero, las que más avisos cierran,
   más una consulta técnica (TQ) para el cliente con todo lo que el plano deja en HOLD o TBD. Cada pregunta trae
   opciones cerradas con el sitio exacto del plano de donde sale cada una. Las dudas que se repiten en muchas piezas
   (21 boquillas sin orientación) se preguntan una vez.
3. **Respuesta** (``apply_answers``): entra como una lectura más, de un ingeniero (precedencia máxima), y el resolutor
   vuelve a correr entero, así que todo lo que dependía de ese dato se recalcula. Sale una versión nueva para
   ``modified_extractions`` (1 fila por versión, con los cambios en columnas) y las preguntas que esa
   respuesta resolvía se cierran solas (``close_answered``).

Filas para ``review_questions`` (migración 0303): ``question_rows``.
"""
from __future__ import annotations

import copy
import hashlib
import json
import uuid
from collections import defaultdict
from typing import Any

from vellum.core.contrato.capas import all_params, model_sha256, params_index, validate_model

MAX_ENGINEER = 3
# La forma del equipo: si sale de un valor por defecto o de una inferencia débil, el IFC parece bueno y no lo es.
# Se pregunta siempre y lo primero, fuera del tope de MAX_ENGINEER (una pregunta por tipo de pieza y dato).
CRITICAL = {"SHELL": ("inner_diameter", "s1"), "NOZZLE": ("s", "face_s", "theta")}
CRITICAL_PRIORITY = 100.0
SEV_W = {"BLOCKER": 8.0, "MAJOR": 3.0, "MINOR": 1.0, "INFO": 0.2}
# Lo que mueve el IFC pesa más que un atributo de la hoja de datos
IMPACT = {"s": 1.0, "theta": 1.0, "face_s": 1.0, "face_distance": 0.8, "nps": 0.9, "rating_class": 0.7, "s0": 1.0,
          "s1": 1.2, "inner_diameter": 1.2, "s_base": 0.9, "x": 1.0, "y": 1.0, "z": 1.0}
# Convenciones que pueden valer para todo un proyecto (y por tanto convertirse en regla con sus guardarraíles).
# Las posiciones y medidas de una pieza (s, theta, TL, diámetros…) nunca: son de ese plano.
CONVENTIONS = {("NOZZLE", "flange_type"), ("NOZZLE", "facing"), ("NOZZLE", "rating_class"),
               ("SUPPORT", "contact_angle"), ("SUPPORT", "base_ring_thickness"), ("PLATFORM", "thickness"),
               ("LADDER", "width")}
PARAM_LABEL = {"theta": "orientación", "s": "elevación", "face_s": "elevación de la cara", "nps": "tamaño",
               "rating_class": "clase", "flange_type": "tipo de brida", "facing": "cara", "face_distance": "proyección",
               "s1": "fin de tramo / TL-TL", "s0": "inicio de tramo", "inner_diameter": "diámetro interior",
               "s_base": "altura del soporte", "contact_angle": "ángulo de contacto", "thickness": "espesor",
               "width": "ancho", "neck_length": "longitud de cuello", "role": "silleta fija o deslizante"}
UNIT = {"s": "mm", "face_s": "mm", "face_distance": "mm", "s0": "mm", "s1": "mm", "inner_diameter": "mm",
        "s_base": "mm", "thickness": "mm", "width": "mm", "neck_length": "mm", "theta": "°", "contact_angle": "°",
        "nps": "″", "rating_class": "#"}


def _fmt(v: Any, prm: str) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    u = UNIT.get(prm, "")
    return f"{v}{u}" if u in ("°", "″", "#") else f"{v} {u}".strip()


TYPE_LABEL = {"NOZZLE": "boquillas", "SHELL": "tramos", "HEAD": "fondos", "SUPPORT": "soportes",
              "PLATFORM": "plataformas", "LADDER": "escaleras"}


def _sid(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]


EM_TO_B = [(r"^shell\.tangent_length$", "SHELL:*.s1"), (r"^shell\.inside_diameter$", "SHELL:*.inner_diameter"),
           (r"^nozzles\[(\w+)\]\.elevation$", "NOZZLE:{0}.s|NOZZLE:{0}.face_s|NOZZLE:{0}.z"),
           (r"^nozzles\[(\w+)\]\.orientation$", "NOZZLE:{0}.theta"), (r"^nozzles\[(\w+)\]\.size$", "NOZZLE:{0}.nps"),
           (r"^nozzles\[(\w+)\]\.rating$", "NOZZLE:{0}.rating_class"),
           (r"^weights\.(\w+)$", "attributes.weights.{0}"), (r"^design\.(\w+)$", "attributes.design.{0}")]


def _b_paths(em_path: str, idx: dict) -> list[str]:
    """Rutas de la capa B que corresponden a una ruta del EquipmentModel (para no preguntar dos veces lo mismo)."""
    import fnmatch
    import re as _re
    for pat, tpl in EM_TO_B:
        m = _re.match(pat, em_path)
        if m:
            outs = [t.format(*m.groups()) for t in tpl.split("|")]
            return [k for k in idx for o in outs if fnmatch.fnmatchcase(k, o)]
    return []


def _name(cid: str) -> str:
    typ, _, key = cid.partition(":")
    if typ == "NOZZLE":
        return key
    if typ == "SHELL":
        return f"Tramo {key}"
    return {"HEAD": "Fondo", "SUPPORT": "Soporte", "PLATFORM": "Plataforma", "LADDER": "Escalera"}.get(typ, typ) +         (f" {key}" if key else "")


def _split(path: str) -> tuple[str, str, str]:
    cid, _, prm = path.rpartition(".")
    typ = cid.split(":", 1)[0] if ":" in cid else cid
    return cid, typ, prm


def _evidence(rids: list[str], rd: dict, docs: dict) -> dict:
    r = next((rd[x] for x in rids if x in rd), None)
    if not r:
        return {}
    b = r.get("bbox")
    return {"source_doc_id": r.get("doc_id"), "source_page_id": r.get("page_id"),
            "source_bbox_pt": {"x0": b[0], "y0": b[1], "x1": b[2], "y1": b[3]} if b else None,
            "source_ref": r.get("ref"), "doc_type": docs.get(r.get("doc_id"), {}).get("doc_type"),
            "raw": r.get("raw")}


def _opt(oid: str, label: str, v: Any = None, unit: str | None = None, ev: dict | None = None) -> dict:
    o = {"option_id": oid, "label": label, "value_num": float(v) if isinstance(v, (int, float)) and
         not isinstance(v, bool) else None, "value_text": v if isinstance(v, str) else None, "unit": unit,
         "source_doc_id": None, "source_page_id": None, "source_bbox_pt": None, "source_ref": None,
         "source_tile_path": None}
    if ev:
        o.update({k: ev.get(k) for k in ("source_doc_id", "source_page_id", "source_bbox_pt", "source_ref")})
    return o


def _weak(typ: str, p: dict) -> bool:
    """Valor que no sale del plano: por defecto, o (en la envolvente) una inferencia de grado D."""
    if p.get("drawing_state"):
        return False  # HOLD/TBD en el plano: va a la consulta del cliente
    if p.get("b") == "DEFAULT":
        return True
    return typ == "SHELL" and p.get("b") == "INFERRED" and p.get("grade") == "D"


def critical_groups(model: dict) -> dict[tuple[str, str], list[str]]:
    """Datos de la forma del equipo sin respaldo del plano, por (tipo de pieza, dato): {("SHELL", "inner_diameter"):
    ["SHELL:1.inner_diameter"], ("NOZZLE", "s"): [...]}. face_s cuenta como s (elevación)."""
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for cid, prm, p in all_params(model):
        typ = cid.split(":", 1)[0]
        if prm in CRITICAL.get(typ, ()) and _weak(typ, p):
            groups[(typ, "s" if prm == "face_s" else prm)].append(f"{cid}.{prm}")
    return dict(groups)


def build_questions(model: dict, readings: dict, *, report: Any = None, verdicts: list[dict] | None = None,
                    hints: list[dict] | None = None, max_engineer: int = MAX_ENGINEER) -> list[dict]:
    """Preguntas de una versión del JSON, ya ordenadas: las del ingeniero (≤ max_engineer) y la TQ del cliente."""
    rd = {r["rid"]: r for r in readings.get("readings", [])}
    docs = {d["doc_id"]: d for d in readings.get("documents", [])}
    idx = params_index(model)
    issues_at: dict[tuple, list[dict]] = defaultdict(list)
    for i in model["issues"]:
        issues_at[(i.get("component"), i.get("param"))].append(i)

    def weight(cid: str, prm: str) -> tuple[int, float]:
        found = issues_at.get((None if cid.startswith("attributes") else cid, prm), [])
        w = sum(SEV_W[i["severity"]] for i in found) or 1.0
        return len(found) or 1, w * IMPACT.get(prm, 0.4 if cid.startswith("attributes") else 0.7)

    cands: list[dict] = []
    seen_paths: set[str] = set()

    # 1. conflictos numéricos: dos documentos no coinciden → elegir uno
    for path, p in idx.items():
        if not p.get("alt") or not isinstance(p.get("v"), (int, float)):
            continue
        cid, typ, prm = _split(path)
        n, w = weight(cid, prm)
        def lbl(v, ev):
            raw = (ev.get("raw") or "").strip()
            where = ev.get("doc_type") or "otra lectura"
            return f"{_fmt(v, prm)} ({where}" + (f": «{raw[:30]}»" if raw and raw != str(v) else "") + ")"
        ev0 = _evidence(p.get("src", []), rd, docs)
        opts = [_opt("o1", lbl(p["v"], ev0), p["v"], UNIT.get(prm), ev0)]
        for k, a in enumerate(p["alt"], 2):
            ev = _evidence(a["src"], rd, docs)
            opts.append(_opt(f"o{k}", lbl(a["v"], ev), a["v"], UNIT.get(prm), ev))
        opts.append(_opt("other", "ninguna: escribo el valor"))
        label = PARAM_LABEL.get(prm, prm)
        cands.append({"kind": "CONFLICT", "audience": "ENGINEER", "field_paths": [path], "options": opts,
                      "current_option_id": "o1", "closes_issues": n, "priority": w * 1.5, "asked_by": "RULES",
                      "question_text": f"{_name(cid)}: las lecturas no coinciden. ¿{label} "
                                       + " o ".join(o["label"] for o in opts[:-1]) + "?",
                      "pattern_key": f"{typ}.{prm}|CONFLICT"})
        seen_paths.add(path)

    # 2. comprobaciones con opciones estructuradas (p. ej. orientación leída frente a su posición en la planta)
    for h in hints or []:
        path = f"{h['component']}.{h['param']}"
        if path in seen_paths or path not in idx:
            continue
        cid, typ, prm = _split(path)
        n, w = weight(cid, prm)
        opts = [_opt(f"o{k}", o["label"], o["v"], o.get("unit"), _evidence(o.get("src", []), rd, docs))
                for k, o in enumerate(h["options"], 1)] + [_opt("other", "ninguna: escribo el valor")]
        cands.append({"kind": "CHECK_FAILED", "audience": "ENGINEER", "field_paths": [path], "options": opts,
                      "current_option_id": "o1", "closes_issues": n, "priority": w * 1.3, "asked_by": "RULES",
                      "question_text": h["question"], "pattern_key": f"{typ}.{prm}|CHECK"})
        seen_paths.add(path)

    # 3. el juez no pudo decidir
    for v in verdicts or []:
        if v.get("verdict") != "REVIEW" or not v.get("evaluated", True) or v["target"] in seen_paths:
            continue
        p = idx.get(v["target"])
        if p is None:
            continue
        cid, typ, prm = _split(v["target"])
        n, w = weight(cid, prm)
        opts = [_opt("o1", f"{p['v']} (actual)", p["v"], p.get("u"), _evidence(p.get("src", []), rd, docs))]
        opts += [_opt(f"o{k}", f"{a['v']}", a["v"], p.get("u"), _evidence(a["src"], rd, docs))
                 for k, a in enumerate(p.get("alt", []), 2)]
        opts.append(_opt("other", "ninguna: escribo el valor"))
        cands.append({"kind": v.get("kind") or "WEAK_INFERENCE", "audience": "ENGINEER", "field_paths": [v["target"]],
                      "options": opts, "current_option_id": "o1", "closes_issues": n, "priority": w * 1.2,
                      "asked_by": "JUDGE", "judge_reason": v.get("reason"),
                      "question_text": f"{cid}: ¿es correcto {PARAM_LABEL.get(prm, prm)} = {p['v']}?",
                      "pattern_key": f"{typ}.{prm}|JUDGE"})
        seen_paths.add(v["target"])

    # 4. lo que falta: agrupado por tipo de pieza y dato (una pregunta para 21 boquillas sin orientación)
    groups: dict[tuple, list[str]] = defaultdict(list)
    for cid, prm, p in all_params(model):
        if p.get("b") == "DEFAULT" and not p.get("drawing_state") and f"{cid}.{prm}" not in seen_paths \
                and not cid.startswith(("frame", "attributes")):
            groups[(cid.split(":", 1)[0], prm)].append(f"{cid}.{prm}")
    for (typ, prm), paths in groups.items():
        sev = max((SEV_W[i["severity"]] for pth in paths for i in issues_at.get(tuple(pth.rsplit(".", 1)), [])),
                  default=1.0)
        if sev < SEV_W["MAJOR"] and (typ, prm) not in CONVENTIONS:
            continue  # detalle menor: se queda con su valor de referencia y su aviso
        vals = {idx[x]["v"] for x in paths}
        cur = idx[paths[0]]["v"]
        same = len(vals) == 1
        label, many = PARAM_LABEL.get(prm, prm), len(paths) > 1
        piece = paths[0].rsplit(".", 1)[0]
        who = f"{len(paths)} {TYPE_LABEL.get(typ, typ.lower())}" if many else             (piece.split(":", 1)[1] if typ == "NOZZLE" else {"SHELL": "La envolvente", "HEAD": "El fondo",
                                                              "SUPPORT": "El soporte"}.get(typ, piece))
        ref = f"se dibuja{'n' if many else ''} con {_fmt(cur, prm)}" if same else "se dibujan con valores de referencia"
        if many:
            text = (f"{who} sin {label} en el plano ({ref}). ¿Falta un documento (orientación, hoja de datos) "
                    "o se aceptan?")
        else:
            text = f"{who}: falta {label} en el plano ({ref}). ¿Cuánto es?"
        opts = [_opt("accept", "aceptar el valor de referencia" + (f" ({_fmt(cur, prm)})" if same else ""),
                     cur if same else None),
                _opt("upload", "falta un documento: lo subo (orientación, hoja de datos…)")]
        if (typ, prm) in CONVENTIONS:
            opts.insert(1, _opt("value_all", "todas llevan otro valor: lo escribo (vale para el proyecto)"))
        else:
            opts.insert(1, _opt("other", "escribo el valor"))
        cands.append({"kind": "MISSING", "audience": "ENGINEER", "field_paths": paths, "options": opts,
                      "current_option_id": "accept", "closes_issues": len(paths),
                      "priority": sev * len(paths) ** 0.7 * IMPACT.get(prm, 0.6),
                      "asked_by": "RULES", "allow_project_scope": (typ, prm) in CONVENTIONS,
                      "question_text": text, "pattern_key": f"{typ}.{prm}|MISSING"})

    # 5. diagnóstico de la capa: la lectura que más comprobaciones fallidas explicaría
    q = getattr(report, "question", None) if report is not None else None
    same = [c for c in cands if q is not None and set(c["field_paths"]) & set(_b_paths(q.path, idx))]
    if same:  # el diagnóstico habla de algo que ya se pregunta: se añade como recomendación a esa pregunta
        import re as _re
        m = _re.search(r"=\s*([-\d.]+)", q.prompt)
        why = q.prompt.split("?", 1)[-1].strip().rstrip(".")
        prm0 = same[0]["field_paths"][0].rsplit(".", 1)[1]
        rec = _fmt(float(m.group(1)), prm0) if m else None
        same[0]["question_text"] += f" La capa recomienda {rec}" + (f": {why[0].lower() + why[1:]}." if why else ".")             if rec else f" {q.prompt}"
        same[0]["priority"] *= 1.5
        q = None
    if q is not None:
        prompt = q.prompt
        for d in docs.values():  # el documento por su tipo, no por su uuid
            prompt = prompt.replace(d["doc_id"], d.get("doc_type") or "documento")
        cands.append({"kind": "CHECK_FAILED", "audience": "ENGINEER", "field_paths": [q.path], "options":
                      [_opt("confirm", "la lectura es correcta"), _opt("other", "está mal: escribo el valor")],
                      "current_option_id": "confirm", "closes_issues": max(1, len(q.closes)),
                      "priority": 3.0 * max(1, len(q.closes)), "asked_by": "RULES",
                      "question_text": prompt,
                      "pattern_key": f"{q.path}|DIAGNOSIS"})

    # Mezcla: un valor mal leído ya dibujado (conflicto, comprobación) pesa más que un hueco marcado, pero un hueco
    # que afecta a muchas piezas también tiene que llegar. Hasta 2 de lo primero y 1 de lo segundo; el resto, por
    # prioridad.
    eng_all = sorted([c for c in cands if c["audience"] == "ENGINEER"], key=lambda c: -c["priority"])
    wrong = [c for c in eng_all if c["kind"] != "MISSING"]
    gaps = [c for c in eng_all if c["kind"] == "MISSING"]
    pick = wrong[:min(2, max_engineer)] + gaps[:1]
    pick += [c for c in eng_all if c not in pick][:max(0, max_engineer - len(pick))]
    eng = sorted(pick[:max_engineer], key=lambda c: -c["priority"])

    # La forma del equipo va primero y siempre: si ya hay una pregunta que la cubre, sube; si no, se crea.
    crit, used = [], set()
    for (typ, prm), paths in critical_groups(model).items():
        have = [c for c in eng_all if set(c["field_paths"]) & set(paths)]
        if have and id(have[0]) in used:
            continue
        if have:
            used.add(id(have[0]))
            q0 = dict(have[0], priority=CRITICAL_PRIORITY + have[0]["priority"])
        else:
            vals = {idx[x]["v"] for x in paths}
            cur, same = idx[paths[0]]["v"], len(vals) == 1
            label, many = PARAM_LABEL.get(prm, prm), len(paths) > 1
            inferred = all(idx[x].get("b") == "INFERRED" for x in paths)
            how = "se ha inferido" if inferred else "va por defecto"
            val = f" = {_fmt(cur, prm)}" if same else ""
            who = f"{len(paths)} {TYPE_LABEL.get(typ, typ.lower())}" if many and typ == "NOZZLE" else \
                {"SHELL": "La envolvente"}.get(typ, paths[0].rsplit(".", 1)[0].split(":", 1)[-1])
            q0 = {"kind": "WEAK_INFERENCE" if inferred else "MISSING", "audience": "ENGINEER", "field_paths": paths,
                  "options": [_opt("accept", f"aceptar{val}", cur if same else None),
                              _opt("other", "escribo el valor"),
                              _opt("upload", "falta un documento: lo subo (plano, hoja de datos…)")],
                  "current_option_id": "accept", "closes_issues": len(paths),
                  "priority": CRITICAL_PRIORITY * IMPACT.get(prm, 1.0) * len(paths) ** 0.3, "asked_by": "RULES",
                  "question_text": f"{who}: {label}{val} no sale del plano ({how}) y da la forma del IFC. "
                                   "¿Cuánto es?",
                  "pattern_key": f"{typ}.{prm}|CRITICAL"}
        crit.append(q0)
    crit_ids = {id(c) for c in eng_all if any(set(c["field_paths"]) & set(q["field_paths"]) for q in crit)}
    eng = sorted(crit, key=lambda c: -c["priority"]) + [c for c in eng if id(c) not in crit_ids]

    # 6. consulta técnica al cliente: todo lo que el plano deja en HOLD o TBD, en una sola pregunta
    held = [f"{c}.{k}" for c, k, p in all_params(model) if p.get("drawing_state")]
    tq = []
    if held:
        labels = ", ".join(sorted({h.rsplit(".", 1)[0].replace("attributes.", "") + " " +
                                   PARAM_LABEL.get(h.rsplit(".", 1)[1], h.rsplit(".", 1)[1]) for h in held})[:8])
        tq = [{"kind": "PROVISIONAL", "audience": "CLIENT", "field_paths": held,
               "options": [_opt("keep", "mantener los valores provisionales del plano"),
                           _opt("other", "el cliente da los valores")],
               "current_option_id": "keep", "closes_issues": len(held), "priority": 1.0 * len(held),
               "asked_by": "RULES", "pattern_key": "HOLD|CLIENT",
               "question_text": f"Consulta técnica: {len(held)} datos en HOLD o TBD en el plano ({labels}"
                                + ("…" if len(held) > 8 else "") + "). ¿Valores definitivos?"}]
    return eng + tq


def triage(questions: list[dict]) -> str:
    """AUTO_APPROVED si no hay nada que preguntar; si no, NEEDS_REVIEW."""
    return "NEEDS_REVIEW" if questions else "AUTO_APPROVED"


def question_rows(questions: list[dict], *, validated_extraction_id: str, modification_id: str | None,
                  equipment_id: str | None, tag: str, rev: int, created_at: Any) -> list[dict]:
    """Filas de review_questions (0303)."""
    rows = []
    for q in questions:
        qid = str(uuid.uuid5(uuid.NAMESPACE_URL, "q|" + "|".join([validated_extraction_id, modification_id or "",
                                                                     q["pattern_key"], *q["field_paths"]])))
        rows.append({"question_id": qid, "validated_extraction_id": validated_extraction_id,
                     "modification_id": modification_id, "equipment_id": equipment_id, "tag": tag, "rev": rev,
                     "audience": q["audience"], "kind": q["kind"], "field_paths": q["field_paths"],
                     "question_text": q["question_text"], "options": q["options"],
                     "current_option_id": q.get("current_option_id"), "closes_issues": q["closes_issues"],
                     "priority": round(float(q["priority"]), 3), "asked_by": q["asked_by"],
                     "judge_reason": q.get("judge_reason"), "pattern_key": q["pattern_key"],
                     "allow_project_scope": bool(q.get("allow_project_scope")), "status": "OPEN",
                     "answer_option_id": None, "answer_value": None, "answer_scope": None, "answered_by": None,
                     "answered_at": None, "result_modification_id": None, "result_rule_key": None, "tq_ref": None,
                     "created_at": created_at})
    return rows


# ------------------------------------------------------------------ respuestas
def _frame_origin_datum(model: dict) -> str:
    f = model["frame"]
    if f["axis"] == "HORIZONTAL":
        return "TL_IZQ"
    return "FONDO_TANQUE" if f["origin"] == "SHELL_BASE" else "BTL"


def _reading_for(model: dict, path: str, value: Any) -> dict | None:
    """El dato que contesta el ingeniero, como lectura de capa A (entidad, clave, campo, datum)."""
    cid, typ, prm = _split(path)
    key = cid.split(":", 1)[1] if ":" in cid else None
    horiz = model["frame"]["axis"] == "HORIZONTAL"
    shells = [c for c in model["components"] if c["type"] == "SHELL"]
    m = {("NOZZLE", "s"): ("elevation", "mm", _frame_origin_datum(model)),
         ("NOZZLE", "face_s"): ("elevation", "mm", _frame_origin_datum(model)),
         ("NOZZLE", "theta"): ("orientation", "deg", "ARRIBA_HORARIO_DESDE_IZQ" if horiz else "NORTE_HORARIO"),
         ("NOZZLE", "nps"): ("size", "in", None), ("NOZZLE", "rating_class"): ("rating", "#", None),
         ("NOZZLE", "flange_type"): ("flange_type", None, None), ("NOZZLE", "facing"): ("facing", None, None),
         ("NOZZLE", "face_distance"): ("projection", "mm", "EJE"), ("NOZZLE", "schedule"): ("schedule", None, None)}
    if (typ, prm) in m:
        f, u, d = m[(typ, prm)]
        return {"entity": "NOZZLE", "key": key, "field": f, "unit": u, "datum": d, "value": value}
    if typ == "SHELL" and len(shells) == 1 and prm in ("s1", "inner_diameter"):
        return {"entity": "SHELL", "key": "SHELL", "field": "tangent_length" if prm == "s1" else "inner_diameter",
                "unit": "mm", "datum": None, "value": value}
    if typ == "SUPPORT" and key == "SKIRT" and prm == "s_base":
        return {"entity": "SUPPORT", "key": "SKIRT", "field": "height", "unit": "mm", "datum": None,
                "value": abs(float(value))}
    if cid.startswith("attributes."):
        grp = cid.split(".", 1)[1]
        ent = {"weights": ("WEIGHT", "WEIGHT"), "design": ("DESIGN_DATA", "DESIGN")}.get(grp)
        if ent:
            return {"entity": ent[0], "key": ent[1], "field": prm, "unit": None, "datum": None, "value": value}
    return None


def apply_answers(readings: dict, base_model: dict, answers: list[dict], *, modification_id: str,
                  validated_extraction_id: str, equipment_id: str | None, modified_by: str, modified_at: str,
                  base_modification_id: str | None = None, resolve_kw: dict | None = None) -> tuple[dict, dict]:
    """answers: [{"field_path", "value", "question_id"?, "instruction"?}]. Vuelve a resolver con las respuestas como
    lecturas del ingeniero y devuelve (JSON nuevo, fila de modified_extractions en el formato de la 0201)."""
    from vellum.fase03_inferencia.resolutor.proceso import resolve
    rd = copy.deepcopy(readings)
    doc0 = rd["documents"][0]["doc_id"] if rd.get("documents") else None
    human: dict[str, str] = {}   # rid de la lectura humana → change_id
    direct: list[dict] = []
    for n, a in enumerate(answers, 1):
        change_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{modification_id}|{n}|{a['field_path']}"))
        r = _reading_for(base_model, a["field_path"], a["value"])
        if r is None:
            direct.append({**a, "change_id": change_id})
            continue
        rid = f"r:human-{_sid(modification_id, a['field_path'])}"
        human[rid] = change_id
        v = r["value"]
        rd["readings"].append({"rid": rid, "entity": r["entity"], "key": r["key"], "field": r["field"],
                               "raw": str(v), "value": v if isinstance(v, (int, float)) else None,
                               "text": v if isinstance(v, str) else None, "unit": r["unit"], "state": "VALUE",
                               "datum": r["datum"], "method": "HUMAN", "doc_id": doc0, "page_id": None,
                               "preproc_version": None, "bbox": None, "ref": None, "ref_type": None, "row": None,
                               "col": None, "conf": 1.0, "data_alert": False,
                               "note": a.get("instruction") or "respuesta del ingeniero"})
    res = resolve(rd, extraction_ids=base_model["inputs"]["extraction_ids"], as_of=modified_at, **(resolve_kw or {}))
    new = res.model
    new["inputs"] = copy.deepcopy(base_model["inputs"])  # misma extracción de origen
    # las lecturas humanas pasan a ser cambios del ingeniero (chg:…), como en el chatbot
    touched = set()
    for cid, k, p in all_params(new):
        srcs = p.get("src", [])
        if any(s in human for s in srcs):
            p["src"] = sorted({f"chg:{human[s]}" if s in human else s for s in srcs})
            if p.get("b") in ("READ", "RECONCILED"):
                p["b"], p["conf"] = "HUMAN", 1.0
                p.pop("rule", None)
                p.pop("data_alert", None)
                touched.add((None if cid.startswith("attributes") else cid, k))
            for a in p.get("alt", []):
                a["src"] = [f"chg:{human[s]}" if s in human else s for s in a["src"]]
    new["issues"] = [i for i in new["issues"] if not ((i.get("component"), i.get("param")) in touched and i["code"] in
                     ("CONFLICT", "DEFAULT_USED", "HOLD", "TBD", "INFERRED", "LOW_CONFIDENCE", "VALIDATION_WARNING"))]
    for i in new["issues"]:
        i["src"] = sorted({f"chg:{human[s]}" if s in human else s for s in i.get("src", [])}) or i.pop("src", None)
        if i.get("src") is None:
            i.pop("src", None)
    if direct:
        from vellum.core.contrato.capas.desglose import param_at
        for a in direct:
            box, name = param_at(new, a["field_path"])
            before = box.get(name)
            p = {"v": a["value"], "b": "HUMAN", "src": [f"chg:{a['change_id']}"], "conf": 1.0}
            if before is not None:
                p["alt"] = [{"v": before["v"], "src": before.get("src") or [f"chg:{a['change_id']}"]}]
                if "u" in before:
                    p["u"], p["raw"] = before["u"], str(a["value"])
            box[name] = p
            cid = a["field_path"].rsplit(".", 1)[0]
            new["issues"] = [i for i in new["issues"] if not (i.get("component") == cid and i.get("param") == name)]
    errs = validate_model(new, readings)
    if errs:
        raise ValueError("la respuesta deja un JSON que no cumple el contrato: " + "; ".join(errs[:5]))
    changes = diff(base_model, new)
    sha = model_sha256(new)
    row = {"modification_id": modification_id, "validated_extraction_id": validated_extraction_id,
           "base_modification_id": base_modification_id, "equipment_id": equipment_id,
           "tag": new["equipment"]["tag"], "rev": new["equipment"]["rev"],
           "instruction": " · ".join(a.get("instruction") or f"{a['field_path']} = {a['value']}" for a in answers),
           "chatbot_session_id": None, "chatbot_model": None, "modified_by": modified_by, "modified_at": modified_at,
           "n_changes": len(changes), "changed_fields": [c["field_path"] for c in changes], "changes": changes,
           "payload": new, "json_sha256": sha}
    return new, row


def diff(a: dict, b: dict) -> list[dict]:
    """Campos que cambian de una versión a otra (incluidos los que se recalculan por depender del contestado)."""
    pa = {f"{c}.{k}": p for c, k, p in all_params(a) if "v" in p}
    pb = {f"{c}.{k}": p for c, k, p in all_params(b) if "v" in p}
    out = []
    for path in sorted(set(pa) | set(pb)):
        x, y = pa.get(path), pb.get(path)
        if x is not None and y is not None and x["v"] == y["v"] and x.get("b") == y.get("b"):
            continue
        cid, _, prm = path.rpartition(".")
        out.append({"field_path": path, "entity_key": cid.split(":", 1)[-1], "field_name": prm,
                    "change_type": "ADD" if x is None else "DELETE" if y is None else "UPDATE",
                    "value_before": None if x is None else json.dumps(x["v"], ensure_ascii=False),
                    "value_after": None if y is None else json.dumps(y["v"], ensure_ascii=False),
                    "unit": (y or x).get("u")})
    return out


def close_answered(open_rows: list[dict], new_questions: list[dict], *, answered: dict[str, dict] | None = None,
                   result_modification_id: str | None = None) -> list[dict]:
    """Estado nuevo de las preguntas abiertas tras recalcular: ANSWERED las contestadas, CLOSED_BY_OTHER las que ya
    no salen (otra respuesta las resolvió), OPEN el resto."""
    still = {(q["pattern_key"], tuple(sorted(q["field_paths"]))) for q in new_questions}
    out = []
    for r in open_rows:
        r = dict(r)
        if answered and r["question_id"] in answered:
            a = answered[r["question_id"]]
            r.update(status="ANSWERED", answer_option_id=a.get("option_id"), answer_value=a.get("value"),
                     answer_scope=a.get("scope", "EQUIPMENT"), answered_by=a.get("by"), answered_at=a.get("at"),
                     result_modification_id=result_modification_id)
        elif r["status"] == "OPEN" and (r["pattern_key"], tuple(sorted(r["field_paths"]))) not in still:
            r.update(status="CLOSED_BY_OTHER", result_modification_id=result_modification_id)
        out.append(r)
    return out

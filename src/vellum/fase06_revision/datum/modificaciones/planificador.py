"""Planificador de modificaciones: de la instrucción del ingeniero (en español o inglés) a un ``EditPlan``.

Determinista, sin red e instantáneo: cubre las operaciones habituales sobre boquillas (elevación, orientación,
proyección, tamaño/DN, clase, cara, brida, servicio, añadir y eliminar; valores absolutos y relativos tipo «sube N1 200
mm»), envolvente (diámetro interior, espesor, TL-TL), fondos, soporte y datos de diseño. Si no entiende una cláusula,
pide aclaración en vez de adivinar. Nunca escribe el JSON: solo propone ``EditOp`` que aplica ``aplicador``.

Viene de ``chatbot/planner.py`` y ``chatbot/models.py`` de hack-tc03, sin los modos con LLM (``auto``, ``databricks``,
``anthropic``): Datum solo usaba el determinista y el ``tool_choice`` forzado que necesitaban da 400 en los 5.5.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Conversión estándar DN (mm) -> NPS (in)
_DN_TO_NPS: dict[int, float] = {
    15: 0.5, 20: 0.75, 25: 1.0, 32: 1.25, 40: 1.5, 50: 2.0, 65: 2.5, 80: 3.0,
    100: 4.0, 125: 5.0, 150: 6.0, 200: 8.0, 250: 10.0, 300: 12.0, 350: 14.0,
    400: 16.0, 450: 18.0, 500: 20.0, 600: 24.0, 650: 26.0, 700: 28.0, 750: 30.0,
    800: 32.0, 900: 36.0, 1000: 40.0, 1050: 42.0, 1200: 48.0,
}

@dataclass
class EditOp:
    """Una operación atómica sobre el JSON del equipo.

    ``target`` usa rutas canónicas independientes del formato de entrada:
    - Boquillas: ``NOZZLE:<MARCA>.elevation|orientation|projection|size|rating|rating_system|facing|flange_type|schedule|service``
      (o ``NOZZLE:<MARCA>`` para ``ADD`` / ``DELETE``).
    - Envolvente: ``SHELL.inner_diameter|thickness|tangent_length``.
    - Fondos: ``HEAD:TOP.thickness|straight_flange`` · ``HEAD:BOTTOM.thickness|straight_flange``.
    - Soporte: ``SUPPORT.height|outer_diameter|thickness|base_ring_od``.
    - Diseño: ``DESIGN.design_pressure|operating_pressure|design_temperature|operating_temperature|corrosion_allowance|material_shell|material_heads|code|fluid``.
    """

    op: str  # UPDATE | ADD | DELETE
    target: str
    value: Any = None
    unit: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "op": self.op,
            "target": self.target,
            "value": self.value,
            "unit": self.unit,
            "params": self.params,
            "reason": self.reason,
        }


@dataclass
class EditPlan:
    """Resultado de interpretar una instrucción del ingeniero antes de escribir nada."""

    instruction: str
    ops: list[EditOp] = field(default_factory=list)
    planner: str = "deterministic"
    warnings: list[str] = field(default_factory=list)
    needs_clarification: bool = False
    clarification: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "instruction": self.instruction,
            "ops": [o.to_dict() for o in self.ops],
            "planner": self.planner,
            "warnings": list(self.warnings),
            "needs_clarification": self.needs_clarification,
            "clarification": self.clarification,
        }


_NUM = r"[-+]?\d+(?:[.,]\d+)?"


def _to_float(txt: str) -> float:
    return float(txt.replace(",", "."))


def _to_mm(val: float, unit: str | None) -> float:
    u = (unit or "mm").strip().lower()
    if u in ("m", "mt", "mts", "metro", "metros"):
        return round(val * 1000.0, 3)
    if u == "cm":
        return round(val * 10.0, 3)
    if u in ("in", '"', "pulgada", "pulgadas"):
        return round(val * 25.4, 3)
    return val


def _extract_model_summary(payload: dict[str, Any]) -> dict[str, Any]:
    """Resumen compacto del modelo base (marcas y valores actuales para resolver cambios relativos y contexto LLM)."""
    nozzles: dict[str, dict[str, Any]] = {}
    if payload.get("schema") == "ga2model.model/1.0":
        tag = (payload.get("equipment") or {}).get("tag")
        for c in payload.get("components") or []:
            if c.get("type") == "NOZZLE":
                mark = str(c.get("id") or "").split(":", 1)[-1]
                p = c.get("params") or {}
                nozzles[mark.upper()] = {
                    "mark": mark,
                    "elevation": (p.get("s") or {}).get("v"),
                    "orientation": (p.get("theta") or {}).get("v"),
                    "projection": (p.get("face_distance") or {}).get("v"),
                    "size": (p.get("nps") or {}).get("v"),
                    "rating": (p.get("rating_class") or {}).get("v"),
                }
    else:
        tag = ((payload.get("tag") or {}).get("value") if isinstance(payload.get("tag"), dict) else payload.get("tag"))
        for n in payload.get("nozzles") or []:
            mark = str((n.get("mark") or {}).get("value") or "")
            if mark:
                nozzles[mark.upper()] = {
                    "mark": mark,
                    "elevation": (n.get("elevation") or {}).get("value"),
                    "orientation": (n.get("orientation") or {}).get("value"),
                    "projection": (n.get("projection") or {}).get("value"),
                    "size": (n.get("size") or {}).get("value"),
                    "rating": (n.get("rating") or {}).get("value"),
                }
    return {"tag": tag, "nozzles": nozzles}


def _split_clauses(instruction: str) -> list[str]:
    """Divide una instrucción compuesta en cláusulas individuales sin romper frases como «añade boquilla ... y ...»."""
    parts = re.split(r"[;\n]+", instruction.strip())
    out: list[str] = []
    # Parte por « y » / « and » solo si lo que sigue empieza por verbo de acción
    verb_split = re.compile(
        r"\s+(?:y|and)\s+(?=(?:sube|baja|cambia|pon|fija|ajusta|mueve|gira|rota|elimina|borra|quita|añade|agrega|crea|set|change|move|delete|remove|add)\b)",
        re.I,
    )
    for p in parts:
        p = p.strip()
        if not p:
            continue
        out.extend(s.strip() for s in verb_split.split(p) if s.strip())
    return out


def _resolve_mark(raw_mark: str, summary: dict[str, Any]) -> str | None:
    key = raw_mark.strip().upper()
    info = summary["nozzles"].get(key)
    return info["mark"] if info else None


def _parse_add_nozzle(clause: str) -> EditOp | None:
    m = re.search(r"\b(?:añade|agrega|crea|add)\s+(?:una\s+|la\s+|new\s+)?(?:boquilla|nozzle)\s+([A-Za-z][A-Za-z0-9_-]*)", clause, re.I)
    if not m:
        return None
    mark = m.group(1).upper()
    params: dict[str, Any] = {}
    if dn := re.search(r"\bDN\s*(\d+)\b", clause, re.I):
        dn_val = int(dn.group(1))
        params["size"] = _DN_TO_NPS.get(dn_val, round(dn_val / 25.4, 2))
    elif nps := re.search(rf"({_NUM})\s*(?:\"|in\b|pulgadas?\b)", clause, re.I):
        params["size"] = _to_float(nps.group(1))
    if rt := re.search(r"(?:clase|class|rating)\s*(\d+)|(\d+)\s*#", clause, re.I):
        params["rating"] = int(rt.group(1) or rt.group(2))
    elif pn := re.search(r"\bPN\s*(\d+)\b", clause, re.I):
        params["rating"] = int(pn.group(1))
        params["rating_system"] = "PN"
    if el := re.search(rf"(?:elevaci[oó]n|elev|el\.?|cota|s\s*=)\s*(?:a\s+|de\s+)?({_NUM})\s*(mm|cm|m)?\b", clause, re.I):
        params["elevation"] = _to_mm(_to_float(el.group(1)), el.group(2))
    if ori := re.search(rf"(?:orientaci[oó]n|[aá]ngulo|theta|azimut)\s*(?:a\s+|de\s+)?({_NUM})\s*(?:°|deg|grados?)?", clause, re.I):
        params["orientation"] = _to_float(ori.group(1)) % 360.0
    elif ang := re.search(rf"(?<![\w.,])({_NUM})\s*(?:°|º|grados?\b|deg\b)", clause, re.I):
        # «… de 4 pulgadas a 90 grados»: un ángulo sin la palabra «orientación» también es la orientación
        params["orientation"] = _to_float(ang.group(1)) % 360.0
    if prj := re.search(rf"(?:proyecci[oó]n|projection|saliente)\s*(?:a\s+|de\s+)?({_NUM})\s*(mm|cm|m)?\b", clause, re.I):
        params["projection"] = _to_mm(_to_float(prj.group(1)), prj.group(2))
    if fc := re.search(r"\b(RF|RTJ|FF|M&F)\b", clause):
        params["facing"] = fc.group(1)
    if ft := re.search(r"\b(WN|SO|SW|BL|LWN)\b", clause):
        params["flange_type"] = ft.group(1)
    if srv := re.search(r"(?:servicio|service)\s+[\"']?([^\"',;]+)[\"']?", clause, re.I):
        params["service"] = srv.group(1).strip()
    return EditOp(op="ADD", target=f"NOZZLE:{mark}", params=params, reason=f"Añadir boquilla {mark}")


def _parse_clause(clause: str, summary: dict[str, Any]) -> tuple[list[EditOp], str | None]:
    """Devuelve ``(ops, error_de_aclaracion)`` para una cláusula individual."""
    # 1. Eliminar boquilla
    if m := re.search(r"\b(?:elimina|borra|quita|delete|remove)\s+(?:la\s+)?(?:boquilla|nozzle)?\s*([A-Za-z][A-Za-z0-9_-]*)\b", clause, re.I):
        raw_mark = m.group(1)
        mark = _resolve_mark(raw_mark, summary)
        if not mark:
            avail = ", ".join(sorted(summary["nozzles"])) or "ninguna"
            return [], f"No encuentro la boquilla {raw_mark!r} (disponibles: {avail})."
        return [EditOp(op="DELETE", target=f"NOZZLE:{mark}", reason=f"Eliminar boquilla {mark}")], None

    # 2. Añadir boquilla
    if add_op := _parse_add_nozzle(clause):
        return [add_op], None

    # 3. Envolvente (SHELL)
    if m := re.search(rf"(?:di[aá]metro\s+interior|inside\s+diameter|\bID\b)\s*(?:de\s+(?:la\s+)?(?:envolvente|virola|shell)\s*)?(?:a|=|de)\s*({_NUM})\s*(mm|cm|m)?\b", clause, re.I):
        val = _to_mm(_to_float(m.group(1)), m.group(2))
        return [EditOp(op="UPDATE", target="SHELL.inner_diameter", value=val, unit="mm", reason="Diámetro interior de envolvente")], None

    if m := re.search(rf"(?:longitud\s+entre\s+tangentes|tangent[\s_-]*length|\bTL[\s-]*TL\b)\s*(?:a|=|de)\s*({_NUM})\s*(mm|cm|m)?\b", clause, re.I):
        val = _to_mm(_to_float(m.group(1)), m.group(2))
        return [EditOp(op="UPDATE", target="SHELL.tangent_length", value=val, unit="mm", reason="Longitud entre tangentes (TL-TL)")], None

    if m := re.search(rf"espesor\s+(?:de\s+(?:la\s+)?)?(?:envolvente|virola|cuerpo|shell)\s*(?:a|=|de)\s*({_NUM})\s*(mm|cm|m)?\b", clause, re.I):
        val = _to_mm(_to_float(m.group(1)), m.group(2))
        return [EditOp(op="UPDATE", target="SHELL.thickness", value=val, unit="mm", reason="Espesor de envolvente")], None

    # 4. Fondos (HEAD)
    if m := re.search(rf"espesor\s+(?:del?\s+)?fondo\s+(superior|inferior|top|bottom)\s*(?:a|=|de)\s*({_NUM})\s*(mm|cm|m)?\b", clause, re.I):
        which = "TOP" if m.group(1).lower() in ("superior", "top") else "BOTTOM"
        val = _to_mm(_to_float(m.group(2)), m.group(3))
        return [EditOp(op="UPDATE", target=f"HEAD:{which}.thickness", value=val, unit="mm", reason=f"Espesor de fondo {which}")], None

    # 5. Soporte (SUPPORT)
    if m := re.search(rf"(?:altura\s+(?:del?\s+)?)?(?:fald[oó]n|skirt|patas|legs)\s*(?:a|=|de)\s*({_NUM})\s*(mm|cm|m)?\b", clause, re.I):
        val = _to_mm(_to_float(m.group(1)), m.group(2))
        return [EditOp(op="UPDATE", target="SUPPORT.height", value=val, unit="mm", reason="Altura de soporte")], None

    if m := re.search(rf"(?:di[aá]metro\s+(?:del?\s+)?)?anillo\s+base\s*(?:a|=|de)\s*({_NUM})\s*(mm|cm|m)?\b", clause, re.I):
        val = _to_mm(_to_float(m.group(1)), m.group(2))
        return [EditOp(op="UPDATE", target="SUPPORT.base_ring_od", value=val, unit="mm", reason="Diámetro de anillo base")], None

    # 6. Datos de diseño (DESIGN)
    if m := re.search(rf"presi[oó]n\s+de\s+(dise[ñn]o|operaci[oó]n)\s*(?:a|=|de)\s*({_NUM})\s*(barg|bar|psig|MPa)?", clause, re.I):
        fld = "design_pressure" if "dise" in m.group(1).lower() else "operating_pressure"
        return [EditOp(op="UPDATE", target=f"DESIGN.{fld}", value=_to_float(m.group(2)), unit=m.group(3) or "barg", reason=f"Presión de {m.group(1)}")], None

    if m := re.search(rf"temperatura\s+de\s+(dise[ñn]o|operaci[oó]n)\s*(?:a|=|de)\s*({_NUM})\s*(°C|C|F)?", clause, re.I):
        fld = "design_temperature" if "dise" in m.group(1).lower() else "operating_temperature"
        return [EditOp(op="UPDATE", target=f"DESIGN.{fld}", value=_to_float(m.group(2)), unit="°C", reason=f"Temperatura de {m.group(1)}")], None

    if m := re.search(rf"(?:sobreespesor\s+de\s+)?corrosi[oó]n\s*(?:a|=|de)\s*({_NUM})\s*(mm|cm)?", clause, re.I):
        val = _to_mm(_to_float(m.group(1)), m.group(2))
        return [EditOp(op="UPDATE", target="DESIGN.corrosion_allowance", value=val, unit="mm", reason="Sobreespesor de corrosión")], None

    if m := re.search(r"material\s+(?:de\s+(?:la\s+)?)?(?:envolvente|shell)\s*(?:a|=)\s*([A-Za-z0-9 ._/-]+)", clause, re.I):
        return [EditOp(op="UPDATE", target="DESIGN.material_shell", value=m.group(1).strip(), reason="Material de envolvente")], None

    # 7. Boquillas (cambios relativos y absolutos)
    # Detecta una marca presente en la cláusula (p. ej. N1, M1, B2, MW1)
    mark_candidates = re.findall(r"\b([A-Za-z]{1,3}\d+[A-Za-z0-9_-]*)\b", clause)
    # Excluir tokens de norma/medida como DN100, PN16, B16
    mark_candidates = [c for c in mark_candidates if not re.fullmatch(r"(?:DN|PN|B|SA|A)\d+", c, re.I)]
    if not mark_candidates:
        return [], None

    raw_mark = mark_candidates[0]
    mark = _resolve_mark(raw_mark, summary)
    if not mark:
        avail = ", ".join(sorted(summary["nozzles"])) or "ninguna"
        return [], f"No encuentro la boquilla {raw_mark!r} en el modelo (disponibles: {avail})."
    cur = summary["nozzles"][mark.upper()]

    # 7a. Relativo: «sube N1 200 mm» / «baja la elevación de N1 150 mm» (solo si NO dice «a <num>» / «= <num>»)
    has_abs_target = bool(re.search(rf"\b(?:a|to|=)\s*{_NUM}", clause, re.I))
    if not has_abs_target and (
        m := re.search(rf"\b(sube|baja|aumenta|reduce|raise|lower)\b.*?({_NUM})\s*(mm|cm|m)\b", clause, re.I)
    ):
        if not re.search(r"(?:orientaci[oó]n|[aá]ngulo|proyecci[oó]n|tama[ñn]o|clase|rating)", clause, re.I):
            if cur["elevation"] is None:
                return [], f"La boquilla {mark} no tiene elevación actual para aplicar un desplazamiento relativo."
            delta = _to_mm(_to_float(m.group(2)), m.group(3))
            if m.group(1).lower() in ("baja", "reduce", "lower"):
                delta = -delta
            new_val = round(float(cur["elevation"]) + delta, 3)
            return [EditOp(op="UPDATE", target=f"NOZZLE:{mark}.elevation", value=new_val, unit="mm",
                           reason=f"Desplazamiento relativo de elevación ({delta:+g} mm)")], None

    # 7b. Relativo ángulo: «gira N1 90°» / «rota N1 -45 grados» (solo si NO dice «a <num>»)
    if not has_abs_target and (
        m := re.search(rf"\b(gira|rota|rotate)\b.*?({_NUM})\s*(?:°|deg|grados?)\b", clause, re.I)
    ):
        if cur["orientation"] is None:
            return [], f"La boquilla {mark} no tiene orientación actual para aplicar un giro relativo."
        new_val = (float(cur["orientation"]) + _to_float(m.group(2))) % 360.0
        return [EditOp(op="UPDATE", target=f"NOZZLE:{mark}.orientation", value=new_val, unit="deg",
                       reason=f"Giro relativo de orientación ({_to_float(m.group(2)):+g}°)")], None

    ops: list[EditOp] = []
    # 7c. Absolutos en boquilla (pueden venir varios juntos para la misma boquilla)
    if m := re.search(rf"(?:elevaci[oó]n|elev|cota|altura)\b.*?(?:a|=)\s*({_NUM})\s*(mm|cm|m)?\b", clause, re.I):
        val = _to_mm(_to_float(m.group(1)), m.group(2))
        ops.append(EditOp(op="UPDATE", target=f"NOZZLE:{mark}.elevation", value=val, unit="mm", reason=f"Elevación de {mark}"))
    elif re.search(r"\b(?:sube|baja|mueve|pon)\b", clause, re.I) and (
        m := re.search(rf"\b(?:a|=)\s*({_NUM})\s*(mm|cm|m)\b", clause, re.I)
    ) and not re.search(r"(?:proyecci[oó]n|projection|saliente|orientaci[oó]n|[aá]ngulo)", clause, re.I):
        val = _to_mm(_to_float(m.group(1)), m.group(2))
        ops.append(EditOp(op="UPDATE", target=f"NOZZLE:{mark}.elevation", value=val, unit="mm", reason=f"Elevación de {mark}"))

    if m := re.search(rf"(?:orientaci[oó]n|[aá]ngulo|azimut|theta|gira|rota)\b.*?(?:a|=)\s*({_NUM})\s*(?:°|deg|grados?)?", clause, re.I):
        ops.append(EditOp(op="UPDATE", target=f"NOZZLE:{mark}.orientation", value=_to_float(m.group(1)) % 360.0, unit="deg",
                          reason=f"Orientación de {mark}"))

    if m := re.search(rf"(?:proyecci[oó]n|projection|saliente|face_distance)\b.*?(?:a|=)\s*({_NUM})\s*(mm|cm|m)?\b", clause, re.I):
        val = _to_mm(_to_float(m.group(1)), m.group(2))
        ops.append(EditOp(op="UPDATE", target=f"NOZZLE:{mark}.projection", value=val, unit="mm", reason=f"Proyección de {mark}"))

    if m := re.search(r"\bDN\s*(\d+)\b", clause, re.I):
        dn_val = int(m.group(1))
        nps_val = _DN_TO_NPS.get(dn_val, round(dn_val / 25.4, 2))
        ops.append(EditOp(op="UPDATE", target=f"NOZZLE:{mark}.size", value=nps_val, unit="in", reason=f"Tamaño de {mark} (DN{dn_val} → {nps_val}\")"))
    elif m := re.search(rf"(?:tama[ñn]o|size|di[aá]metro|nps)\b.*?(?:a|=)\s*({_NUM})\s*(?:\"|in\b|pulgadas?\b)?", clause, re.I):
        ops.append(EditOp(op="UPDATE", target=f"NOZZLE:{mark}.size", value=_to_float(m.group(1)), unit="in", reason=f"Tamaño de {mark}"))
    elif m := re.search(rf"\b(?:a|=)\s*({_NUM})\s*(?:\"|pulgadas?\b)", clause, re.I):
        ops.append(EditOp(op="UPDATE", target=f"NOZZLE:{mark}.size", value=_to_float(m.group(1)), unit="in", reason=f"Tamaño de {mark}"))

    if m := re.search(r"(?:clase|class|rating)\b.*?(?:a|=)?\s*(\d+)\s*#?|(?:\ba\s+)(\d+)\s*#", clause, re.I):
        rating_val = int(m.group(1) or m.group(2))
        ops.append(EditOp(op="UPDATE", target=f"NOZZLE:{mark}.rating", value=rating_val, reason=f"Clase de {mark}"))
    elif m := re.search(r"\bPN\s*(\d+)\b", clause, re.I):
        ops.append(EditOp(op="UPDATE", target=f"NOZZLE:{mark}.rating", value=int(m.group(1)), reason=f"Rating PN de {mark}"))
        ops.append(EditOp(op="UPDATE", target=f"NOZZLE:{mark}.rating_system", value="PN", reason=f"Sistema PN de {mark}"))

    if m := re.search(r"(?:cara|facing)\b.*?(?:a|=)\s*(RF|RTJ|FF|M&F)\b", clause, re.I):
        ops.append(EditOp(op="UPDATE", target=f"NOZZLE:{mark}.facing", value=m.group(1).upper(), reason=f"Cara de brida de {mark}"))

    if m := re.search(r"(?:brida|flange_type|tipo)\b.*?(?:a|=)\s*(WN|SO|SW|BL|LWN)\b", clause, re.I):
        ops.append(EditOp(op="UPDATE", target=f"NOZZLE:{mark}.flange_type", value=m.group(1).upper(), reason=f"Tipo de brida de {mark}"))

    if m := re.search(r"(?:servicio|service)\b.*?(?:a|=)\s*[\"']?([^\"',;]+)[\"']?", clause, re.I):
        ops.append(EditOp(op="UPDATE", target=f"NOZZLE:{mark}.service", value=m.group(1).strip(), reason=f"Servicio de {mark}"))

    return ops, None


def _plan_deterministic(payload: dict[str, Any], instruction: str) -> EditPlan:
    summary = _extract_model_summary(payload)
    clauses = _split_clauses(instruction)
    all_ops: list[EditOp] = []
    unparsed: list[str] = []
    errors: list[str] = []

    for cl in clauses:
        ops, err = _parse_clause(cl, summary)
        if err:
            errors.append(err)
        elif ops:
            all_ops.extend(ops)
        else:
            unparsed.append(cl)

    if errors or unparsed or not all_ops:
        msgs = errors + ([f"No he podido interpretar con seguridad: {'; '.join(unparsed)}"] if unparsed else [])
        if not msgs:
            msgs = ["Indica qué elemento y qué valor quieres cambiar (p. ej. «sube la elevación de N1 a 4850 mm»)."]
        return EditPlan(
            instruction=instruction,
            ops=all_ops,
            planner="deterministic",
            needs_clarification=True,
            clarification=" ".join(msgs),
        )
    return EditPlan(instruction=instruction, ops=all_ops, planner="deterministic")


def plan_edits(payload: dict[str, Any], instruction: str) -> EditPlan:
    """Planifica los cambios de una instrucción sobre el JSON de base (capa B)."""
    instruction = instruction.strip()
    if not instruction:
        return EditPlan(instruction="", needs_clarification=True, clarification="La instrucción está vacía.")
    return _plan_deterministic(payload, instruction)

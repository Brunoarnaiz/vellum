"""Aplicación de un ``EditPlan`` sobre el JSON definitivo (capa B): la versión nueva y sus cambios.

Nunca toca el JSON de base. Devuelve el JSON completo de la versión nueva, la lista de cambios en el formato de
``modified_extractions.changes`` y la fila lista para guardar. Antes de devolverla comprueba que cumple el contrato
(``capas.validate_model``) y la firma con ``capas.model_sha256``, que es lo que recalcula el motor IFC al compilarla.

Viene de ``chatbot/applier.py`` de hack-tc03, solo la capa B (la fase 03 de vellum solo escribe capa B; la ruta de
``EquipmentModel`` y la orden de ``ops.ifc_jobs`` no se migran: el tramo IFC del orquestador compila las versiones
MODIFIED sin cola). Con cuatro correcciones, porque lo que escribía no pasaba el contrato:

* Un parámetro cambiado lleva solo lo que admite el esquema: la unidad (``u``) y el texto (``raw``) solo en los
  atributos (datos de diseño), y la temperatura en ``degC``, no en «°C».
* Una boquilla nueva es completa: ``kind``, montaje, medidas de norma de ``core.normas`` como las pone la fase 03, lo
  que el ingeniero no dijo como DEFAULT con su aviso DEFAULT_USED, y en su sitio del orden D8 (no al final).
* Cambiar el tamaño, la clase o el schedule de una boquilla recalcula sus derivados de norma (DN, cuello y brida) si
  son de norma; lo leído del plano no se toca.
* Borrar una boquilla quita también sus avisos, y el valor del ingeniero quita también el aviso DATA_ALERT de su
  parámetro (ya no es la lectura dudosa).
"""

from __future__ import annotations

import copy
import datetime as dt
import uuid
from dataclasses import dataclass, field
from typing import Any

from vellum.core.contrato import capas
from vellum.core.normas import bridas as FL
from vellum.core.normas import tuberia as PIPE

from .planificador import EditOp, EditPlan

# Campo del planificador → parámetro de una boquilla en la capa B
CAMPOS_BOQUILLA: dict[str, str] = {
    "elevation": "s", "s": "s", "orientation": "theta", "theta": "theta", "projection": "face_distance",
    "face_distance": "face_distance", "size": "nps", "nps": "nps", "rating": "rating_class",
    "rating_class": "rating_class", "rating_system": "rating_system", "facing": "facing", "flange_type": "flange_type",
    "schedule": "schedule", "service": "service", "offset": "offset",
}
UNIDAD_GEOMETRICA = {"s": "mm", "theta": "deg", "face_distance": "mm", "nps": "in", "offset": "mm"}

# Datos de diseño (attributes.design): unidad del contrato ("" en los de texto)
UNIDADES_DISENO: dict[str, str] = {
    "design_pressure": "barg", "external_pressure": "barg", "operating_pressure": "barg", "test_pressure": "barg",
    "design_temperature": "degC", "min_design_temperature": "degC", "operating_temperature": "degC",
    "corrosion_allowance": "mm", "material_shell": "", "material_heads": "", "code": "", "fluid": "",
}
_UNIDAD_CONTRATO = {"°C": "degC", "ºC": "degC", "C": "degC", "degc": "degC"}
_ENUM_CONTRATO = {"PN": "EN_1092_1", "ASME": "ASME_B16_5", "M&F": "MFM"}

_VALID_RATINGS_ASME = {150, 300, 400, 600, 900, 1500, 2500}
_VALID_RATINGS_PN = {6, 10, 16, 25, 40, 63, 100, 160, 250, 320, 420}
# Avisos de un parámetro que dejan de valer cuando el ingeniero pone su valor (DATA_ALERT: hack-tc03 lo dejaba, y el
# campo seguía saliendo como «dato no garantizado» aunque ya fuese el del ingeniero)
_AVISOS_QUE_RESUELVE = ("CONFLICT", "DEFAULT_USED", "HOLD", "TBD", "INFERRED", "LOW_CONFIDENCE", "VALIDATION_WARNING",
                        "DATA_ALERT")


@dataclass
class VersionNueva:
    """La versión que sale de aplicar un plan, lista para ``modified_extractions``."""

    modification_id: str
    payload: dict[str, Any]
    json_sha256: str
    changes: list[dict[str, Any]]
    fila: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


def _fmt_val(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _r1(x: float) -> float:
    return round(float(x), 1)


def _check_value(field_name: str, val: Any) -> Any:
    """Comprobaciones físicas mínimas antes de aceptar el cambio."""
    if field_name in ("inner_diameter", "thickness", "tangent_length", "height", "outer_diameter",
                      "base_ring_od", "projection", "face_distance", "size", "nps"):
        num = float(val)
        if num <= 0:
            raise ValueError(f"{field_name} debe ser positivo (recibido: {val})")
        return num
    if field_name in ("elevation", "s", "offset", "straight_flange", "corrosion_allowance",
                      "design_pressure", "operating_pressure"):
        num = float(val)
        if field_name in ("straight_flange", "corrosion_allowance") and num < 0:
            raise ValueError(f"{field_name} no puede ser negativo (recibido: {val})")
        return num
    if field_name in ("orientation", "theta"):
        return float(val) % 360.0
    if field_name in ("rating", "rating_class"):
        num = int(round(float(val)))
        if num not in (_VALID_RATINGS_ASME | _VALID_RATINGS_PN):
            raise ValueError(f"Clase/rating no reconocido: {num} (ASME: {sorted(_VALID_RATINGS_ASME)}, "
                             f"PN: {sorted(_VALID_RATINGS_PN)})")
        return num
    if field_name in ("design_temperature", "operating_temperature"):
        return float(val)
    if isinstance(val, str):
        val = val.strip()
        return _ENUM_CONTRATO.get(val.upper(), val) if field_name in ("rating_system", "facing") else val
    return val


def _change_entry(field_path: str, entity_key: str, field_name: str, change_type: str,
                  before: Any, after: Any, unit: str | None) -> dict[str, Any]:
    return {"field_path": field_path, "entity_key": entity_key, "field_name": field_name, "change_type": change_type,
            "value_before": _fmt_val(before), "value_after": _fmt_val(after), "unit": unit}


def _poner(box: dict[str, Any], nombre: str, valor: Any, change_id: str, *, unidad: str | None = None) -> Any:
    """Pone el valor del ingeniero (HUMAN) y guarda el anterior en ``alt``. ``unidad``: solo en atributos."""
    antes = box.get(nombre)
    v_antes = antes.get("v") if isinstance(antes, dict) else None
    e: dict[str, Any] = {"v": valor, "b": "HUMAN", "src": [f"chg:{change_id}"], "conf": 1.0}
    if unidad is not None:
        e["u"] = unidad
        e["raw"] = f"{_fmt_val(valor)} {unidad}".strip()
    if v_antes is not None and v_antes != valor:
        e["alt"] = [{"v": v_antes, "src": antes.get("src") or [f"chg:{change_id}"]}]
    box[nombre] = e
    return v_antes


def _por_defecto(box: dict[str, Any], issues: list[dict], cid: str, nombre: str, valor: Any, mensaje: str) -> None:
    """Un valor que el ingeniero no dio: DEFAULT, con su aviso (como ``default`` de la fase 03)."""
    box[nombre] = {"v": valor, "b": "DEFAULT", "rule": "DEFAULT.DATUM_NOZZLE_ADD@1", "conf": 0}
    issues.append({"code": "DEFAULT_USED", "severity": "MINOR", "component": cid, "param": nombre,
                   "message": mensaje})


def _quitar_avisos(model: dict[str, Any], cid: str | None, param: str | None = None) -> None:
    model["issues"] = [i for i in model.get("issues") or []
                       if not (i.get("component") == cid and (param is None or (
                           i.get("param") == param and i.get("code") in _AVISOS_QUE_RESUELVE)))]


def _norma(p: dict[str, Any], cid: str, cambios: list[dict], warnings: list[str], *, nueva: bool) -> None:
    """DN, sistema de clase, cuello y brida de una boquilla a partir de su NPS, su clase y su schedule, como los pone
    la fase 03. En una boquilla existente solo recalcula los que son de norma (nunca lo leído ni lo del ingeniero)."""
    nps = float(p["nps"]["v"])
    if not PIPE.is_standard_nps(nps):
        warnings.append(f"{cid}: NPS {nps:g} fuera de la serie estándar; DN, cuello y brida sin recalcular")
        return
    rating = int(round(float(p["rating_class"]["v"])))
    sched = (p.get("schedule") or {}).get("v")
    asme = (p.get("rating_system") or {}).get("v", "ASME_B16_5").startswith("ASME")
    fl = FL.flange(nps, rating) if asme and FL.is_standard_rating(rating) else None
    nuevos: dict[str, dict] = {
        "dn": {"v": float(PIPE.nps_to_dn(nps)), "b": "STANDARD", "src": [f"{cid}.nps"], "rule": "STD.NPS_TO_DN@1"},
        "neck_outer_diameter": {"v": _r1(PIPE.pipe_od(nps)), "b": "STANDARD", "src": [f"{cid}.nps"],
                                "rule": "STD.ASME_B36_10M@2018"},
        "neck_thickness": ({"v": _r1(PIPE.wall_thickness(nps, sched)), "b": "STANDARD",
                            "src": [f"{cid}.nps", f"{cid}.schedule"], "rule": "STD.ASME_B36_10M@2018"} if sched else
                           {"v": _r1(PIPE.wall_thickness(nps)), "b": "STANDARD", "src": [f"{cid}.nps"],
                            "rule": "STD.ASME_B36_10M_STD_WALL@2018"}),
    }
    if asme:
        nuevos["rating_system"] = {"v": "ASME_B16_47A" if nps > 24 else "ASME_B16_5", "b": "DERIVED",
                                   "src": [f"{cid}.nps", f"{cid}.rating_class"], "rule": "STD.RATING_SYSTEM_BY_NPS@1"}
    if fl is not None:
        base = ({"b": "INFERRED", "rule": "STD.ASME_B16_47_EXTRAPOLATED@1", "grade": "C"} if fl.estimated else
                {"b": "STANDARD", "rule": "STD.ASME_B16_5@2020"})
        for k, v in (("flange_outer_diameter", fl.od), ("flange_thickness", fl.thickness)):
            nuevos[k] = {"v": _r1(v), "src": [f"{cid}.nps", f"{cid}.rating_class"], **base}
    elif not nueva:
        warnings.append(f"{cid}: brida sin recalcular (clase {rating} fuera de ASME B16.5)")
    mark = cid.split(":", 1)[1]
    for k, e in nuevos.items():
        actual = p.get(k)
        derivado = actual is None or actual.get("b") in ("STANDARD", "DERIVED") or \
            str(actual.get("rule") or "").startswith("STD.")
        if not (nueva or derivado) or (actual is not None and actual.get("v") == e["v"]):
            continue
        e = {**e, "conf": 0.9, **({"grade": "B"} if e["b"] == "STANDARD" else {"grade": "A"} if e["b"] == "DERIVED"
                                  else {})}
        p[k] = e
        if not nueva:
            cambios.append(_change_entry(f"{cid}.{k}", mark, k, "UPDATE", (actual or {}).get("v"), e["v"],
                                         "mm" if k != "rating_system" else None))


def _clave_d8(c: dict[str, Any]) -> tuple:
    return capas.ORDER.index(c["type"]), capas.natkey(c["id"].split(":", 1)[1])


def _apply_capa_b(payload: dict[str, Any], ops: list[EditOp], modification_id: str
                  ) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    new = copy.deepcopy(payload)
    comps: list[dict[str, Any]] = new.setdefault("components", [])
    new.setdefault("issues", [])
    changes: list[dict[str, Any]] = []
    warnings: list[str] = []

    def _find_nozzle(mark: str) -> tuple[int, dict[str, Any]] | tuple[None, None]:
        m_up = mark.upper()
        for idx, c in enumerate(comps):
            if c.get("type") == "NOZZLE":
                cid = str(c.get("id") or "")
                if cid.split(":", 1)[-1].upper() == m_up or cid.upper() == m_up:
                    return idx, c
        return None, None

    for i, op in enumerate(ops, 1):
        change_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{modification_id}|{i}|{op.target}"))
        t = op.target

        if t.startswith("NOZZLE:"):
            mark, _, campo = t[len("NOZZLE:"):].partition(".")
            idx, nz = _find_nozzle(mark)

            if op.op == "DELETE":
                if nz is None:
                    raise ValueError(f"La boquilla {mark} no existe en el modelo")
                comps.pop(idx)
                _quitar_avisos(new, nz["id"])
                changes.append(_change_entry(f"NOZZLE:{mark}", mark, "nozzle", "DELETE", mark, None, None))
                continue

            if op.op == "ADD":
                if nz is not None:
                    raise ValueError(f"La boquilla {mark} ya existe en el modelo")
                comps.append(_boquilla_nueva(new, mark, op.params, change_id, warnings))
                comps.sort(key=_clave_d8)
                p = op.params
                changes.append(_change_entry(
                    f"NOZZLE:{mark}", mark, "nozzle", "ADD", None,
                    f'{p.get("size", 2.0)}"-{p.get("rating", 150)}# s={p.get("elevation", 1000.0)}mm '
                    f'θ={p.get("orientation", 0.0)}°', None))
                continue

            if nz is None:
                raise ValueError(f"La boquilla {mark} no existe en el modelo")
            if campo not in CAMPOS_BOQUILLA:
                raise ValueError(f"Campo de boquilla no soportado: {campo}")
            b_name = CAMPOS_BOQUILLA[campo]
            val = _check_value(b_name, op.value)
            params = nz.setdefault("params", {})
            before = _poner(params, b_name, val, change_id)
            _quitar_avisos(new, nz.get("id"), b_name)
            if before != val:
                changes.append(_change_entry(f"{nz['id']}.{b_name}", mark, b_name, "UPDATE", before, val,
                                             op.unit or UNIDAD_GEOMETRICA.get(b_name)))
                if b_name in ("nps", "rating_class", "schedule", "rating_system"):
                    _norma(params, nz["id"], changes, warnings, nueva=False)
            continue

        if t.startswith("SHELL."):
            campo = t.split(".", 1)[1]
            shells = [c for c in comps if c.get("type") == "SHELL"]
            if not shells:
                raise ValueError("El modelo no tiene componente SHELL")
            sh0, sh_last = shells[0], shells[-1]
            p0, plast = sh0.setdefault("params", {}), sh_last.setdefault("params", {})
            val = _check_value(campo, op.value)
            if campo == "tangent_length":
                s0 = float((p0.get("s0") or {}).get("v") or 0.0)
                old_s1 = float((plast.get("s1") or {}).get("v") or 0.0)
                new_s1 = s0 + float(val)
                _poner(plast, "s1", new_s1, change_id)
                _quitar_avisos(new, sh_last.get("id"), "s1")
                for hd in comps:
                    if hd.get("type") == "HEAD" and str(hd.get("id") or "") in ("HEAD:TOP", "HEAD:END", "HEAD:ROOF"):
                        _poner(hd.setdefault("params", {}), "s_tangent", new_s1, change_id)
                if old_s1 != new_s1:
                    changes.append(_change_entry(f"{sh_last['id']}.s1", sh_last["id"].split(":", 1)[-1],
                                                 "s1", "UPDATE", old_s1, new_s1, "mm"))
            elif campo in ("inner_diameter", "thickness"):
                before = _poner(p0, campo, val, change_id)
                _quitar_avisos(new, sh0.get("id"), campo)
                if before != val:
                    changes.append(_change_entry(f"{sh0['id']}.{campo}", sh0["id"].split(":", 1)[-1],
                                                 campo, "UPDATE", before, val, "mm"))
            else:
                raise ValueError(f"Campo SHELL no soportado: {campo}")
            continue

        if t.startswith("HEAD:"):
            which, _, campo = t[len("HEAD:"):].partition(".")
            which_up = which.upper()
            candidates = ("HEAD:TOP", "HEAD:END", "HEAD:ROOF") if which_up == "TOP" else ("HEAD:BOTTOM", "HEAD:START")
            hd = next((c for c in comps if c.get("type") == "HEAD" and str(c.get("id") or "").upper() in candidates),
                      None)
            if hd is None:
                raise ValueError(f"No se encontró el fondo {which_up}")
            val = _check_value(campo, op.value)
            before = _poner(hd.setdefault("params", {}), campo, val, change_id)
            _quitar_avisos(new, hd.get("id"), campo)
            if before != val:
                changes.append(_change_entry(f"{hd['id']}.{campo}", which_up, campo, "UPDATE", before, val, "mm"))
            continue

        if t.startswith("SUPPORT."):
            campo = t.split(".", 1)[1]
            sup = next((c for c in comps if c.get("type") == "SUPPORT"), None)
            if sup is None:
                raise ValueError("El modelo no tiene componente SUPPORT")
            sp = sup.setdefault("params", {})
            val = _check_value(campo, op.value)
            if campo == "height":
                shells = [c for c in comps if c.get("type") == "SHELL"]
                s0 = float((shells[0].get("params", {}).get("s0") or {}).get("v") or 0.0) if shells else 0.0
                new_s_base = s0 - float(val)
                before = _poner(sp, "s_base", new_s_base, change_id)
                _quitar_avisos(new, sup.get("id"), "s_base")
                if before != new_s_base:
                    changes.append(_change_entry(f"{sup['id']}.s_base", sup["id"].split(":", 1)[-1],
                                                 "s_base", "UPDATE", before, new_s_base, "mm"))
            else:
                before = _poner(sp, campo, val, change_id)
                _quitar_avisos(new, sup.get("id"), campo)
                if before != val:
                    changes.append(_change_entry(f"{sup['id']}.{campo}", sup["id"].split(":", 1)[-1],
                                                 campo, "UPDATE", before, val, "mm"))
            continue

        if t.startswith("DESIGN."):
            campo = t.split(".", 1)[1]
            if campo not in UNIDADES_DISENO:
                raise ValueError(f"Campo de diseño no soportado: {campo}")
            val = _check_value(campo, op.value)
            design_box = new.setdefault("attributes", {}).setdefault("design", {})
            u = _UNIDAD_CONTRATO.get(op.unit or "", op.unit) or UNIDADES_DISENO[campo]
            before = _poner(design_box, campo, val, change_id, unidad=u)
            _quitar_avisos(new, None, campo)
            if before != val:
                changes.append(_change_entry(f"attributes.design.{campo}", "DESIGN", campo, "UPDATE", before, val, u))
            continue

        raise ValueError(f"Destino de cambio no soportado: {t}")

    return new, changes, warnings


def _boquilla_nueva(model: dict[str, Any], mark: str, p_in: dict[str, Any], change_id: str,
                    warnings: list[str]) -> dict[str, Any]:
    """Una boquilla radial completa sobre la primera carcasa: lo dicho por el ingeniero (HUMAN), lo que no dijo por
    defecto (DEFAULT con aviso) y las medidas de norma."""
    cid = f"NOZZLE:{mark.upper()}"
    host = next((c["id"] for c in model["components"] if c.get("type") == "SHELL"), None)
    if host is None:
        raise ValueError("El modelo no tiene carcasa (SHELL) donde montar la boquilla")
    sistema = _ENUM_CONTRATO.get(str(p_in.get("rating_system") or "").upper(), p_in.get("rating_system"))
    if sistema and sistema != "ASME_B16_5":
        raise ValueError("Una boquilla nueva se da en clase ASME (150#, 300#…); PN todavía no se admite al añadir")
    params: dict[str, Any] = {}
    issues = model["issues"]
    valores = [  # (parámetro, clave del planificador, comprobación, por defecto, aviso si falta)
        ("nps", "size", "nps", 2.0, "Tamaño no indicado: 2\" por defecto"),
        ("rating_class", "rating", "rating_class", 150, "Clase no indicada: 150# por defecto"),
        ("flange_type", "flange_type", "flange_type", "WN", "Tipo de brida no indicado: WN por defecto"),
        ("facing", "facing", "facing", "RF", "Cara de brida no indicada: RF por defecto"),
        ("s", "elevation", "s", 1000.0, "Elevación no indicada: 1000 mm por defecto"),
        ("theta", "orientation", "theta", 0.0, "Orientación no indicada: 0° por defecto"),
        ("face_distance", "projection", "face_distance", 1200.0, "Proyección no indicada: 1200 mm por defecto"),
    ]
    for nombre, clave, chk, defecto, aviso in valores:
        if p_in.get(clave) is not None:
            _poner(params, nombre, _check_value(chk, p_in[clave]), change_id)
        else:
            _por_defecto(params, issues, cid, nombre, _check_value(chk, defecto), aviso)
    params["offset"] = {"v": 0.0, "b": "DEFAULT", "rule": "DEFAULT.DATUM_NOZZLE_ADD@1", "conf": 0}
    issues.append({"code": "DEFAULT_USED", "severity": "MINOR", "component": cid, "param": "offset",
                   "message": "Boquilla radial sin desplazamiento (offset 0)"})
    if p_in.get("service"):
        _poner(params, "service", str(p_in["service"]).strip(), change_id)
    _norma(params, cid, [], warnings, nueva=True)          # dn, rating_system, cuello y brida
    return {"id": cid, "type": "NOZZLE", "kind": "NOZZLE", "host": host, "mount": "RADIAL", "params": params}


def apply_plan(base: dict[str, Any], plan: EditPlan, *, modified_by: str, chatbot_session_id: str | None = None,
               chatbot_model: str | None = None, now: dt.datetime | None = None) -> VersionNueva:
    """Aplica ``plan`` sobre la versión ``base`` (una fila de ``versiones.leer``) y devuelve la versión nueva.
    ValueError si el plan no aplica, no cambia nada o la versión resultante no cumple el contrato."""
    if plan.needs_clarification:
        raise ValueError(plan.clarification or "La instrucción necesita aclaración antes de aplicarse")
    if not plan.ops:
        raise ValueError("El plan no contiene ninguna operación de cambio")
    if base["payload"].get("schema") != capas.MODEL_VERSION:
        raise ValueError(f"La versión de base no es capa B ({capas.MODEL_VERSION})")

    ts = (now or dt.datetime.now(dt.UTC)).replace(tzinfo=None, microsecond=0)
    vx, mod_base = base["validated_extraction_id"], base["modification_id"]
    # id determinista para la trazabilidad chg:<id>; luego se sella con el hash final (como en hack-tc03)
    seed_id = str(uuid.uuid5(uuid.NAMESPACE_URL,
                             f"mod|{vx}|{mod_base or 'v0'}|{modified_by}|{ts.isoformat()}|{plan.instruction}"))
    new_payload, changes, warnings = _apply_capa_b(base["payload"], plan.ops, seed_id)
    if not changes:
        raise ValueError("La instrucción no produce ningún cambio respecto a la versión de base")
    errores = capas.validate_model(new_payload)
    if errores:
        raise ValueError("La versión resultante no cumple el contrato: " + "; ".join(errores[:3]))

    sha = capas.model_sha256(new_payload)
    mod_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"mod|{vx}|{mod_base or 'v0'}|{sha}|{ts.isoformat()}|{modified_by}"))
    fila = {
        "modification_id": mod_id, "validated_extraction_id": vx, "base_modification_id": mod_base,
        "equipment_id": base["equipment_id"], "tag": base["tag"], "rev": base["rev"], "instruction": plan.instruction,
        "chatbot_session_id": chatbot_session_id, "chatbot_model": chatbot_model, "modified_by": modified_by,
        "modified_at": ts.replace(tzinfo=dt.UTC).isoformat(), "n_changes": len(changes),
        "changed_fields": [c["field_path"] for c in changes], "changes": changes, "payload": new_payload,
        "json_sha256": sha,
    }
    return VersionNueva(mod_id, new_payload, sha, changes, fila, list(plan.warnings) + warnings)

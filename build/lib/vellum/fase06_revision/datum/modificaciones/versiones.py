"""Las versiones del JSON definitivo de un equipo, en el almacén: listarlas, leer una, guardar una nueva y quién
puede hacerlo.

Una versión es la de la inferencia (``validated_extractions``, versión 0) o una modificación
(``modified_extractions``). Forman un árbol: cada modificación sale de otra (``base_modification_id``) o de la 0, y dos
ingenieros sobre la misma base abren dos ramas; nunca se sobrescribe. Como en el resto de vellum, las versiones
validadas SUPERSEDED o REJECTED (y sus modificaciones) ya no cuentan.

Guardar una versión solo escribe ``modified_extractions`` (y pasa la 0 a MODIFIED): su IFC y su fila de
``extracted_fields`` los hace el tramo IFC del orquestador (``python -m vellum ifc run``), que recoge las versiones
MODIFIED sin cola.

Viene de ``DatabricksStore`` de ``chatbot/store.py`` de hack-tc03, sin ``SqliteStore`` ni la cola ``ops.ifc_jobs``: el
estado del IFC de cada versión sale de ``ifc_artifacts`` y ``ifc_models``.
"""

from __future__ import annotations

from typing import Any

EXCLUIDAS = ("SUPERSEDED", "REJECTED")


def _texto(v: Any) -> str:
    return "" if v is None else (v.isoformat() if hasattr(v, "isoformat") else str(v))


def _arbol(versiones: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``version_no``, ``is_latest``, ``is_head`` y ``n_branches`` dentro de cada JSON original."""
    grupos: dict[str, list[dict[str, Any]]] = {}
    for v in versiones:
        grupos.setdefault(v["validated_extraction_id"], []).append(v)
    out: list[dict[str, Any]] = []
    for grp in grupos.values():
        ordenadas = [x for x in grp if x["source_table"] == "VALIDATED"] + sorted(
            (x for x in grp if x["source_table"] == "MODIFIED"), key=lambda x: (_texto(x["created_at"]), x["json_id"]))
        hijos: dict[str, int] = {}
        for i, v in enumerate(ordenadas):
            v["version_no"] = i
            if v.get("base_json_id"):
                hijos[v["base_json_id"]] = hijos.get(v["base_json_id"], 0) + 1
        cabezas = 0
        for v in ordenadas:
            v["is_latest"] = v["version_no"] == len(ordenadas) - 1
            v["is_head"] = hijos.get(v["json_id"], 0) == 0
            cabezas += v["is_head"]
        for v in ordenadas:
            v["n_branches"] = cabezas
        out.extend(ordenadas)
    return out


def listar(db, tag: str, rev: int | None = None) -> list[dict[str, Any]]:
    """Las versiones de un equipo (y revisión), en árbol, con el estado del IFC de cada una."""
    igual = {"tag": tag} | ({"rev": rev} if rev is not None else {})
    validas = [v for v in db.leer("validated_extractions", ["validated_extraction_id", "equipment_id", "tag", "rev",
                                                            "status", "created_at", "json_sha256"], igual=igual)
               if (v["status"] or "VALIDATED") not in EXCLUIDAS]
    out = [{"json_id": v["validated_extraction_id"], "source_table": "VALIDATED",
            "validated_extraction_id": v["validated_extraction_id"], "modification_id": None, "base_json_id": None,
            "equipment_id": v["equipment_id"], "tag": v["tag"], "rev": v["rev"], "status": v["status"],
            "created_by": "INFERENCE", "created_at": v["created_at"], "instruction": None, "n_changes": 0,
            "changed_fields": [], "json_sha256": v["json_sha256"]} for v in validas]
    ids = {v["validated_extraction_id"] for v in validas}
    if ids:
        for m in db.leer("modified_extractions", ["modification_id", "validated_extraction_id", "base_modification_id",
                                                  "equipment_id", "tag", "rev", "modified_by", "modified_at",
                                                  "instruction", "n_changes", "changed_fields", "json_sha256"],
                         en={"validated_extraction_id": sorted(ids)}):
            out.append({"json_id": m["modification_id"], "source_table": "MODIFIED",
                        "validated_extraction_id": m["validated_extraction_id"],
                        "modification_id": m["modification_id"],
                        "base_json_id": m["base_modification_id"] or m["validated_extraction_id"],
                        "equipment_id": m["equipment_id"], "tag": m["tag"], "rev": m["rev"], "status": "MODIFIED",
                        "created_by": m["modified_by"], "created_at": m["modified_at"], "instruction": m["instruction"],
                        "n_changes": m["n_changes"] or 0, "changed_fields": list(m["changed_fields"] or []),
                        "json_sha256": m["json_sha256"]})
    _estado_ifc(db, out)
    return _arbol(out)


def _estado_ifc(db, versiones: list[dict[str, Any]]) -> None:
    """El último IFC compilado de cada versión (DRAFT · VALIDATED · REJECTED) y si está publicado en ifc_models."""
    ids = sorted({v["json_id"] for v in versiones})
    ultimo: dict[str, dict] = {}
    publicados: set[str] = set()
    if ids:
        for a in db.leer("ifc_artifacts", ["artifact_id", "snapshot_id", "status", "created_at"],
                         en={"snapshot_id": ids}):
            if a["snapshot_id"] not in ultimo or _texto(a["created_at"]) > _texto(ultimo[a["snapshot_id"]]["created_at"]):
                ultimo[a["snapshot_id"]] = a
        publicados = {p["snapshot_id"] for p in db.leer("ifc_models", ["snapshot_id"], en={"snapshot_id": ids})}
    for v in versiones:
        a = ultimo.get(v["json_id"])
        v["ifc_artifact_id"] = a["artifact_id"] if a else None
        v["ifc_status"] = a["status"] if a else "SIN_COMPILAR"
        v["ifc_publicado"] = v["json_id"] in publicados


def leer(db, validated_extraction_id: str, modification_id: str | None = None) -> dict[str, Any]:
    """Una versión con su JSON completo. KeyError si no existe."""
    vx = db.leer("validated_extractions", ["validated_extraction_id", "equipment_id", "tag", "rev", "payload",
                                           "json_sha256", "status"],
                 igual={"validated_extraction_id": validated_extraction_id})
    if not vx:
        raise KeyError(f"No existe la versión validada {validated_extraction_id}")
    v = vx[0]
    base = {"source_table": "VALIDATED", "json_id": validated_extraction_id,
            "validated_extraction_id": validated_extraction_id, "modification_id": None,
            "equipment_id": v["equipment_id"], "tag": v["tag"], "rev": v["rev"], "payload": v["payload"],
            "json_sha256": v["json_sha256"], "status": v["status"]}
    if modification_id is None:
        return base
    mx = db.leer("modified_extractions", ["modification_id", "equipment_id", "tag", "rev", "payload", "json_sha256"],
                 igual={"modification_id": modification_id, "validated_extraction_id": validated_extraction_id})
    if not mx:
        raise KeyError(f"No existe la modificación {modification_id} de {validated_extraction_id}")
    m = mx[0]
    return {**base, "source_table": "MODIFIED", "json_id": modification_id, "modification_id": modification_id,
            "equipment_id": m["equipment_id"] or v["equipment_id"], "tag": m["tag"], "rev": m["rev"],
            "payload": m["payload"], "json_sha256": m["json_sha256"], "status": "MODIFIED"}


def base(db, tag: str, rev: int | None, json_id: str | None) -> tuple[dict | None, dict | None]:
    """La versión sobre la que se planifica: la pedida (``json_id``) o la cabeza más reciente de la última revisión.
    Devuelve (versión, None) o (None, respuesta de error para el modelo)."""
    vs = listar(db, tag, rev)
    if not vs:
        return None, {"estado": "SIN_DATOS",
                      "motivo": f"No hay versión validada de {tag}" + (f" rev {rev}" if rev is not None else "") + ".",
                      "siguiente_paso": "Informa al usuario de que la inferencia (fase 03) aún no ha volcado este equipo."}
    if json_id:
        v = next((x for x in vs if x["json_id"] == json_id), None)
        if v is None:
            return None, {"estado": "ERROR", "motivo": f"No existe json_id={json_id} para {tag}.",
                          "siguiente_paso": "Usa ver_versiones para consultar los ids válidos."}
    else:
        v = max(vs, key=lambda x: (x["rev"] or 0, x["version_no"], _texto(x["created_at"])))
    return leer(db, v["validated_extraction_id"], v["modification_id"]), None


def guardar(db, version) -> None:
    """Guarda una ``VersionNueva`` en modified_extractions y pasa su JSON original de VALIDATED a MODIFIED."""
    vx = version.fila["validated_extraction_id"]
    with db.transaccion():
        db.guardar("modified_extractions", [version.fila], "modification_id")
        estado = db.leer("validated_extractions", ["status"], igual={"validated_extraction_id": vx})
        if estado and (estado[0]["status"] or "VALIDATED") == "VALIDATED":
            db.actualizar("validated_extractions", [{"validated_extraction_id": vx, "status": "MODIFIED"}],
                          "validated_extraction_id")


def puede_escribir(db, user_id: str | None, equipment_id: str | None) -> bool:
    """Si el usuario puede guardar versiones del equipo: ADMIN activo, o dueño o miembro con WRITE de algún plano del
    equipo (la regla de ``sec.puede_escribir_plan``, con el usuario activo)."""
    if not user_id:
        return False
    u = db.leer("app_users", ["role", "active"], igual={"user_id": user_id})
    if not u or not u[0]["active"]:
        return False
    if u[0]["role"] == "ADMIN":
        return True
    if not equipment_id:
        return False
    planos = db.leer("plan_acl", ["doc_family_id", "owner_id"], igual={"equipment_id": equipment_id})
    if any(str(p["owner_id"]) == str(user_id) for p in planos if p["owner_id"]):
        return True
    familias = [p["doc_family_id"] for p in planos]
    return bool(familias) and any(m["access"] == "WRITE" for m in db.leer(
        "plan_members", ["access"], igual={"user_id": user_id}, en={"doc_family_id": familias}))

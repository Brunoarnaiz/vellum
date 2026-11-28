"""Publicación: como máximo un IFC por equipo y revisión en ``ifc_models``, el de la versión vigente del JSON y solo si
pasó los controles.

Primero se elige la versión vigente del JSON (nunca se busca una antigua que haya pasado): la más reciente entre
``validated_extractions`` y ``modified_extractions`` de ese equipo y revisión (``modified_at`` ordena las
modificaciones; con igual fecha gana MODIFIED). Si su JSON original está REJECTED o SUPERSEDED, no se publica nada. De
esa versión cuenta su compilación más reciente, y se publica solo si:

* su estado es VALIDATED (pasaron G08, G09 y G10 y no hay faults bloqueantes), con ``schema_valid`` e ``ids_valid``;
* tiene mediciones de G10 y todas en PASS;
* G11 pasó o no había referencia comparable (``PASS``, ``REFERENCE_INCOMPATIBLE`` o
  ``SKIPPED_REFERENCE_UNAVAILABLE``). Una referencia ilegible o un FAIL bloquean; un G11 ausente, también.

Si la compilación vigente no se puede publicar, se quita la publicación anterior de ese equipo y revisión: lo
publicado siempre corresponde al JSON actual.

Viene de hack-tc03: ``ga2model/ifc/publication.py`` y las vistas ``v_ifc_source_versions``, ``v_ifc_current`` y
``v_ifc_publishable`` de la migración 0404. Allí el «motor vigente» salía de la cola (``ops.ifc_jobs``); sin cola,
cuenta la compilación más reciente de la versión vigente. La cola llega con el orquestador.
"""
from __future__ import annotations

from typing import Any

from vellum.core.almacen import Almacen

G11_PUBLICABLES = ("PASS", "REFERENCE_INCOMPATIBLE", "SKIPPED_REFERENCE_UNAVAILABLE")
FUENTES_EXCLUIDAS = ("REJECTED", "SUPERSEDED")
COLUMNAS_MODELO = ["artifact_id", "equipment_id", "snapshot_id", "extraction_id", "tag", "rev", "uri", "sha256",
                   "ifc_schema", "compiler_version", "schema_valid", "ids_valid", "status", "created_at"]


def _texto(v: Any) -> str:
    return "" if v is None else (v if isinstance(v, str) else v.isoformat())


def version_vigente(db: Almacen, equipment_id: str, rev: int | str) -> dict[str, Any] | None:
    """La versión vigente del JSON de un equipo y revisión: ``source_table``, ``json_id``, ``json_sha256``,
    ``written_at`` y ``source_status`` (el estado de su JSON original). ``None`` si no hay ninguna."""
    rev_txt = str(rev)
    validas = db.leer("validated_extractions",
                      ["validated_extraction_id", "equipment_id", "rev", "json_sha256", "status", "created_at"])
    por_id = {v["validated_extraction_id"]: v for v in validas}
    versiones = [
        {"source_table": "VALIDATED", "json_id": v["validated_extraction_id"], "json_sha256": v.get("json_sha256"),
         "written_at": v.get("created_at"), "prioridad": 0, "source_status": v.get("status")}
        for v in validas if v.get("equipment_id") == equipment_id and str(v.get("rev")) == rev_txt
    ]
    for m in db.leer("modified_extractions",
                     ["modification_id", "validated_extraction_id", "equipment_id", "rev", "json_sha256",
                      "modified_at"]):
        v = por_id.get(m["validated_extraction_id"], {})
        if (m.get("equipment_id") or v.get("equipment_id")) == equipment_id and str(m.get("rev")) == rev_txt:
            versiones.append({"source_table": "MODIFIED", "json_id": m["modification_id"],
                              "json_sha256": m.get("json_sha256"), "written_at": m.get("modified_at"),
                              "prioridad": 1, "source_status": v.get("status")})
    if not versiones:
        return None
    versiones.sort(key=lambda x: (_texto(x["written_at"]), x["prioridad"], x["json_id"]), reverse=True)
    out = versiones[0]
    out.pop("prioridad")
    return out


def artefacto_vigente(db: Almacen, equipment_id: str, rev: int | str) -> dict[str, Any] | None:
    """La compilación más reciente de la versión vigente (fila de ``ifc_artifacts``), o ``None``."""
    ver = version_vigente(db, equipment_id, rev)
    if ver is None or (ver.get("source_status") or "VALIDATED") in FUENTES_EXCLUIDAS:
        return None
    arts = db.leer("ifc_artifacts", COLUMNAS_MODELO,
                   igual={"equipment_id": equipment_id, "rev": str(rev), "snapshot_id": ver["json_id"]})
    if not arts:
        return None
    arts.sort(key=lambda a: (_texto(a.get("created_at")), a["artifact_id"]), reverse=True)
    return arts[0]


def motivo_no_publicable(db: Almacen, art: dict[str, Any]) -> str | None:
    """Por qué no se puede publicar un artefacto, o ``None`` si se puede."""
    if art.get("status") != "VALIDATED":
        return f"estado {art.get('status')}"
    if not art.get("schema_valid"):
        return "G08: esquema no válido o sin validar"
    if not art.get("ids_valid"):
        return "G09: IDS no cumplido o sin validar"
    insp = db.leer("ifc_inspections", ["result"], igual={"artifact_id": art["artifact_id"]})
    if not insp:
        return "G10: sin inspección"
    if any(i["result"] != "PASS" for i in insp):
        return "G10: inspección con fallos"
    ref = db.leer("reference_comparisons", ["status"], igual={"artifact_id": art["artifact_id"]})
    if not ref:
        return "G11: sin comparación con la referencia"
    if ref[0]["status"] not in G11_PUBLICABLES:
        return f"G11: {ref[0]['status']}"
    return None


def publicar(db: Almacen, equipment_id: str, rev: int | str) -> dict[str, Any]:
    """Sincroniza ``ifc_models`` para un equipo y revisión. Devuelve ``{"artifact_id", "publicado", "motivo"}``.

    Idempotente: publica (o actualiza) la compilación vigente si se puede y, si no, quita lo publicado."""
    art = artefacto_vigente(db, equipment_id, rev)
    motivo = "sin compilación de la versión vigente" if art is None else motivo_no_publicable(db, art)
    with db.transaccion():
        if motivo is None:
            db.guardar("ifc_models", [art], ["equipment_id", "rev"], actualizar="*")
        else:
            db.borrar("ifc_models", igual={"equipment_id": equipment_id, "rev": str(rev)})
    return {"artifact_id": art["artifact_id"] if art else None, "publicado": motivo is None, "motivo": motivo}

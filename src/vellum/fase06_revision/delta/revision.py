"""Delta de una compilación con la revisión anterior del mismo equipo: diff semántico, resumen de impacto, diff
IFC↔IFC, BCF y la fila de ``revision_diffs``.

Se hace en dos momentos, porque el motor IFC necesita el delta para escribir el IFC:

1. ``delta_revision(previo, modelo)``: antes de compilar. Diff semántico con las disciplinas de cada cambio ya
   puestas (las rellena ``summarize``); ese ``RevisionDelta`` entra en el IFC de la fase 04
   (``compilar_version(..., diferenciar=delta_revision)``) y su pset ``GA2M_RevisionDiff`` lleva ``Disciplines``.
2. ``comparar(...)``: con el IFC ya compilado y validado. Resume el delta (disciplinas, horas), compara IFC↔IFC por
   GlobalId con el de la revisión anterior, escribe el BCF y los informes y arma la fila de ``revision_diffs``. El IFC
   de cambios (``model_diff.ifc``, verde, ámbar y rojo fantasma) lo escribe la fase 04; aquí llega su clave en el
   bucket ``ifc``.

``guardar_delta`` sube los informes al bucket ``reports`` (misma carpeta que los de la compilación:
``<snapshot_id>/<artifact_id>/``) y guarda la fila. ``changes.bcf`` va en ``bcf_uri``.

Viene de hack-tc03: la parte de ``compile_and_inspect_bundle`` (``ga2model/ifc/tables.py``) que corría cuando había
``previous_model``. Allí ``changes_json``, ``ifc_diff_json`` y ``summary_json`` eran texto; aquí son ``jsonb``.
"""
from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

import ifcopenshell
from pydantic import BaseModel, ConfigDict

from vellum.core.almacen import Almacen
from vellum.core.contrato import esquema as S

from .bcf import write_bcf
from .impacto import ExecutiveSummary, summarize
from .semantica import RevisionDelta, diff, diff_ifc

INFORMES = ("revision_diff.json", "diff_ifc.json", "executive_summary.json")


class DeltaRevision(BaseModel):
    """El delta completo de una compilación con la anterior: la fila de ``revision_diffs`` y sus ficheros."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    diff_id: str
    revision_diff: dict[str, Any]          # fila de revision_diffs
    revision_delta: RevisionDelta
    resumen: ExecutiveSummary
    ifc_diff: dict[str, Any]
    carpeta: str                           # <snapshot_id>/<artifact_id> en el bucket reports
    ficheros: dict[str, str]               # nombre en el bucket reports → fichero local


def delta_revision(previo: S.EquipmentModel, modelo: S.EquipmentModel) -> RevisionDelta:
    """Diff semántico ``previo`` → ``modelo`` listo para el IFC: ``summarize`` pone en cada cambio sus disciplinas,
    como hacía el original antes de escribir el IFC. ``summarize`` no lee lo que escribe: resumir otra vez en
    ``comparar`` da lo mismo."""
    rev_delta = diff(previo, modelo)
    summarize(rev_delta, modelo, previo)
    return rev_delta


def comparar(
    modelo: S.EquipmentModel,
    previo: S.EquipmentModel,
    rev_delta: RevisionDelta,
    *,
    ifc: str | Path | ifcopenshell.file,
    ifc_previo: str | Path | ifcopenshell.file,
    assembly: Any,
    artifact_id: str,
    previous_artifact_id: str | None,
    carpeta: str,
    compared_at: str,
    diff_ifc_uri: str | None = None,
    equipment_id: str | None = None,
    out_dir: str | Path | None = None,
) -> DeltaRevision:
    """Compara el IFC compilado con el de la revisión anterior y prepara la fila y los informes.

    ``rev_delta`` es el delta ``previo`` → ``modelo`` que se escribió en el IFC (``delta_revision``). ``ifc`` es el IFC ya escrito (se compara el fichero, no la memoria) e ``ifc_previo`` el de la revisión anterior
    (el de su artefacto o, si no está, uno escrito desde su modelo). ``assembly`` es la geometría del modelo actual
    (``build_assembly(modelo)`` de la fase 04): de ahí salen las cámaras del BCF. ``carpeta`` es
    ``<snapshot_id>/<artifact_id>``, donde van los informes en el bucket ``reports``."""
    resumen = summarize(rev_delta, modelo, previo)
    ifc_diff_data = diff_ifc(ifc_previo, ifc)

    rdir = Path(out_dir or tempfile.mkdtemp(prefix="vellum-delta-"))
    rdir.mkdir(parents=True, exist_ok=True)
    bcf_file = write_bcf(rev_delta, modelo, rdir / "changes.bcf", summary=resumen, assembly=assembly)
    (rdir / "revision_diff.json").write_text(rev_delta.model_dump_json(indent=1), encoding="utf-8")
    (rdir / "diff_ifc.json").write_text(json.dumps(ifc_diff_data, ensure_ascii=False, indent=1), encoding="utf-8")
    (rdir / "executive_summary.json").write_text(resumen.to_json(), encoding="utf-8")

    diff_id = hashlib.sha256(
        f"{artifact_id}|{previous_artifact_id or S.content_hash(previo)}|{rev_delta.rev_a}|{rev_delta.rev_b}".encode()
    ).hexdigest()[:16]
    fila = {
        "diff_id": diff_id,
        "artifact_id": artifact_id,
        "previous_artifact_id": previous_artifact_id,
        "equipment_id": equipment_id,
        "tag": modelo.tag_value,
        "rev_from": str(rev_delta.rev_a),
        "rev_to": str(rev_delta.rev_b),
        "has_changes": bool(rev_delta.changes),
        "n_root_causes": resumen.n_root_causes,
        "n_changes_total": resumen.n_changes_total,
        "n_pending": resumen.n_pending,
        "n_administrative": resumen.n_administrative,
        "headline": resumen.headline,
        "diff_ifc_uri": diff_ifc_uri,
        "bcf_uri": f"{carpeta}/changes.bcf",
        "changes_json": json.loads(rev_delta.model_dump_json()),
        "ifc_diff_json": json.loads(json.dumps(ifc_diff_data, ensure_ascii=False)),
        "summary_json": json.loads(resumen.to_json()),
        "compared_at": compared_at,
    }
    ficheros = {"changes.bcf": str(bcf_file), **{n: str(rdir / n) for n in INFORMES}}
    return DeltaRevision(diff_id=diff_id, revision_diff=fila, revision_delta=rev_delta, resumen=resumen,
                         ifc_diff=ifc_diff_data, carpeta=carpeta, ficheros=ficheros)


def guardar_delta(db: Almacen, d: DeltaRevision) -> None:
    """Sube el BCF y los informes al bucket ``reports`` y guarda la fila de ``revision_diffs``.

    Va después de guardar la compilación: ``revision_diffs.artifact_id`` apunta a ``ifc_artifacts``."""
    db.subir_varios("reports", [(Path(local), f"{d.carpeta}/{nombre}") for nombre, local in d.ficheros.items()])
    db.guardar("revision_diffs", [d.revision_diff], "diff_id", actualizar="*")

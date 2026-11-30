"""Una orden del motor IFC de principio a fin: compilar (fase 04) → validar G08–G11 (fase 05) → delta con la
revisión anterior (fase 06) → guardar.

1. Revisión anterior del mismo TAG (``ordenes.revision_anterior``), si la hay.
2. ``compilar_version`` (fase 04) con lo que en hack-tc03 hacía ``detect_faults`` por dentro: los validadores de
   ingeniería y las comprobaciones de las reglas de la fase 03, y el diff semántico de la fase 06 con la revisión
   anterior, que se escribe en el IFC.
3. ``validar`` (fase 05) con el IFC de referencia del equipo, si está registrado (``documents``, REFERENCE_MODEL).
4. Con revisión anterior: ``model_diff.ifc`` (fase 04, con los faults ya validados) y ``comparar`` (fase 06): resumen,
   IFC↔IFC con el IFC de la anterior (el de su artefacto o, si no está, uno escrito desde su modelo), BCF y la fila de
   ``revision_diffs``.
5. Guardar: compilación, validación y delta, en ese orden (las filas de G10, G11 y el delta apuntan a
   ``ifc_artifacts``). Hasta que no se guarda la validación, la versión sigue pendiente.

Si algo falla, la orden sale ``FAILED`` con el ``error_type`` de ``ops.ifc_jobs``: ``NOT_FOUND``, ``HASH_MISMATCH`` o
``INVALID_JSON`` (al leer la versión), ``IFC_INVALID`` (compilar, validar o comparar) o ``TRANSIENT`` (al guardar; es
el único que tiene sentido reintentar: el motor es determinista). Sin cola no hay reintentos programados: la siguiente
pasada vuelve a intentar las que sigan pendientes.

Viene de hack-tc03: ``process_job`` de ``ga2model/ifc/queue_worker.py``, ``_compile_job`` y ``_flush_batch`` del notebook
``11_12_ifc_pipeline.py`` y el encadenado de ``compile_and_inspect_bundle`` (``ga2model/ifc/tables.py``).
"""
from __future__ import annotations

import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vellum.core.almacen import Almacen
from vellum.fase03_inferencia.reglas.motor import run_checks
from vellum.fase03_inferencia.validadores import validate_model
from vellum.fase04_motor_ifc.cambios import escribir_ifc_cambios, ifc_revision_anterior
from vellum.fase04_motor_ifc.compilacion import compilar_version, guardar_compilacion
from vellum.fase04_motor_ifc.entrada import JobError
from vellum.fase04_motor_ifc.geometria import build_assembly
from vellum.fase05_validacion_ifc.controles import guardar_validacion, validar
from vellum.fase05_validacion_ifc.g11_referencia import buscar_referencia
from vellum.fase06_revision.delta import comparar, delta_revision, guardar_delta

from .ordenes import RevisionAnterior, revision_anterior

RETRYABLE_ERRORS = ("TRANSIENT",)


@dataclass
class Resultado:
    ifc_job_id: str
    json_id: str | None
    status: str                          # SUCCEEDED · FAILED
    artifact_id: str | None = None
    artifact_status: str | None = None   # VALIDATED · DRAFT · REJECTED
    diff_id: str | None = None           # fila de revision_diffs, si había revisión anterior
    error_type: str | None = None
    detail: str | None = None

    @property
    def retryable(self) -> bool:
        return self.error_type in RETRYABLE_ERRORS


def comprobar_reglas(model: Any) -> list[Any]:
    """Las comprobaciones de las reglas de inferencia sin los validadores (esos entran aparte, como en el original)."""
    return run_checks(model, include_validators=False)


def _ifc_anterior_local(db: Almacen, anterior: RevisionAnterior) -> Path | None:
    """El IFC del artefacto anterior, bajado del bucket ``ifc``. Si no está, ``None`` (se escribe desde su modelo)."""
    if not anterior.uri:
        return None
    try:
        return db.bajar("ifc", anterior.uri)
    except Exception:
        return None


def procesar(db: Almacen, orden: Mapping[str, Any], *, out_dir: str | Path | None = None,
             timestamp: str | None = None, fase03: bool = True, include_ids: bool = True,
             tolerances: Any = None) -> Resultado:
    """Compila, valida, compara y guarda la versión de una orden. ``fase03=False`` compila sin los validadores ni las
    reglas de la fase 03 (solo para pruebas: los faults salen incompletos)."""
    job_id, json_id = orden["ifc_job_id"], orden["json_id"]
    work = Path(out_dir or tempfile.mkdtemp(prefix="vellum-ifc-"))

    def fallo(tipo: str, detalle: str) -> Resultado:
        return Resultado(job_id, json_id, "FAILED", error_type=tipo, detail=detalle[:2000])

    anterior = revision_anterior(db, orden)
    try:
        comp = compilar_version(
            db, orden["source_table"], json_id,
            json_sha256=orden["json_sha256"],
            out_dir=work / "ifc",
            schema=orden.get("ifc_schema") or "IFC4",
            compiler_version=orden["engine_version"],
            timestamp=timestamp,
            validar=validate_model if fase03 else None,
            comprobar=comprobar_reglas if fase03 else None,
            guardar=False,
            revision_anterior=anterior.model if anterior is not None else None,
            diferenciar=delta_revision,
        )
    except JobError as err:
        return fallo(err.error_type, err.detail)
    except Exception as exc:
        return fallo("IFC_INVALID", f"{type(exc).__name__}: {exc}")

    equipment_id = comp.ifc_artifact.get("equipment_id")
    try:
        ref = buscar_referencia(db, equipment_id=equipment_id, tag=comp.model.tag_value)
        v = validar(comp.ifc_path, comp.model, comp.assembly, artifact_id=comp.artifact_id,
                    fault_report=comp.fault_report, reference_ifc=ref[0] if ref else None,
                    reference_uri=ref[1] if ref else None, tolerances=tolerances, include_ids=include_ids,
                    timestamp=comp.created_at, equipment_id=equipment_id)
        delta = None
        if anterior is not None:
            escribir_ifc_cambios(comp, v.fault_report)
            delta = comparar(
                comp.model, anterior.model, comp.revision_delta,
                ifc=comp.ifc_path,
                ifc_previo=ifc_revision_anterior(comp, _ifc_anterior_local(db, anterior)),
                assembly=build_assembly(comp.model),     # el BCF mira a las piezas del modelo, sin plantilla
                artifact_id=comp.artifact_id,
                previous_artifact_id=anterior.artifact_id,
                carpeta=comp.uri.rsplit("/", 1)[0],
                compared_at=comp.created_at,
                diff_ifc_uri=comp.diff_uri,
                equipment_id=equipment_id,
                out_dir=work / "delta",
            )
    except Exception as exc:
        return fallo("IFC_INVALID", f"{type(exc).__name__}: {exc}")

    try:
        guardar_compilacion(db, comp)
        guardar_validacion(db, v)
        if delta is not None:
            guardar_delta(db, delta)
    except Exception as exc:
        return fallo("TRANSIENT", f"escritura: {type(exc).__name__}: {exc}")
    return Resultado(job_id, json_id, "SUCCEEDED", artifact_id=comp.artifact_id, artifact_status=v.status,
                     diff_id=delta.diff_id if delta is not None else None)

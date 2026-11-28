"""Los cuatro controles sobre un IFC compilado y su resultado: G08 esquema, G09 IDS, G10 geometría y G11 referencia.

El IFC se reabre desde disco y se tesela una sola vez (las mallas se reutilizan en G08, G10 y G11). Con el resultado,
el artefacto queda:

* ``VALIDATED`` si pasan G08, G09 y G10 y no hay faults bloqueantes abiertos (los de pesos no cuentan:
  ``NO_BLOQUEAN_IFC``);
* ``REJECTED`` si falla el esquema o la geometría;
* ``DRAFT`` en otro caso (visible, pero no se publica).

G11 no cambia el estado: decide la publicación (``publicacion``).

Lo que necesita de la fase 04 (el modelo compilado, el ``Assembly`` esperado y el informe de faults) llega como
parámetro; quien encadena las fases se lo pasa desde ``Compilacion``.

Viene de hack-tc03: la parte de controles de ``compile_and_inspect_bundle`` y ``NO_BLOQUEAN_IFC`` de
``ga2model/ifc/tables.py``. Los resultados de G08–G11 ya no van a ``ops.execution_gates``: G08 y G09 quedan en
``ifc_artifacts`` (``schema_valid``, ``ids_valid``), G10 en ``ifc_inspections`` y G11 en ``reference_comparisons``.
"""
from __future__ import annotations

import datetime as dt
import json
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from vellum.core.almacen import Almacen
from vellum.core.contrato import esquema as S
from vellum.core.contrato.faults import FaultReport

from .g08_esquema import ValidationReport, validate_ifc
from .g10_geometria import InspectionReport, InspectionTolerances, inspect_ifc
from .g11_referencia import evaluate_reference
from .lectura import iter_meshes, open_ifc

# Faltas bloqueantes que no retienen el IFC (siguen en el informe de faltas y en el dashboard para revisarlas): los
# validadores de pesos miran atributos, no la geometría. El 27/11 dejaban en DRAFT KU-V-110 y KP-T-710 (un peso sin
# unidad leído como toneladas) y KX-C-0003 (peso de la prueba en taller frente a vacío + agua).
NO_BLOQUEAN_IFC = frozenset({"VAL:WEIGHT_ORDER", "VAL:TEST_WEIGHT", "VAL:STEEL_WEIGHT"})


class ResultadoControl(BaseModel):
    """Resultado de un control: ``codigo`` (G08…G11), ``resultado`` (PASS · FAIL · REVIEW_REQUIRED ·
    SKIPPED_REFERENCE_UNAVAILABLE) y ``motivo`` (IFC_SCHEMA_OK, IDS_FAILED, GEOMETRY_MISMATCH, NO_REFERENCE_IFC…)."""

    codigo: str
    resultado: str
    motivo: str


class Validacion(BaseModel):
    """Lo que dejan los cuatro controles sobre un artefacto."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    artifact_id: str
    equipment_id: str | None = None
    status: str                                  # VALIDATED · DRAFT · REJECTED
    schema_valid: bool                           # G08: 0 errores de esquema
    ids_valid: bool                              # G09
    controles: list[ResultadoControl]
    ifc_inspections: list[dict[str, Any]]        # filas de G10
    reference_comparison: dict[str, Any]         # fila de G11
    fault_report: FaultReport                    # el de la compilación más los faults del inspector
    validation_report: ValidationReport
    inspection_report: InspectionReport

    def control(self, codigo: str) -> ResultadoControl:
        return next(c for c in self.controles if c.codigo == codigo)

    @property
    def validation_passed(self) -> bool:
        return self.validation_report.ok

    @property
    def inspection_passed(self) -> bool:
        return self.inspection_report.passed


def _ahora() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def validar(
    ifc_path: str | Path,
    model: S.EquipmentModel,
    assembly: Any,
    *,
    artifact_id: str,
    fault_report: FaultReport | None = None,
    reference_ifc: str | Path | None = None,
    reference_uri: str | None = None,
    tolerances: InspectionTolerances | None = None,
    include_ids: bool = True,
    timestamp: str | None = None,
    equipment_id: str | None = None,
) -> Validacion:
    """Ejecuta G08, G09, G10 y G11 sobre el IFC ``ifc_path`` y decide el estado del artefacto.

    ``model``, ``assembly`` y ``fault_report`` son los de la compilación (``Compilacion``). ``reference_ifc`` es el
    fichero local de la referencia (``None`` si el equipo no tiene) y ``reference_uri``, si se da, lo que se guarda
    como su ruta (la clave en Storage en lugar de la ruta local). ``timestamp`` fija ``inspected_at`` y
    ``compared_at`` (por defecto, ahora)."""
    ts = timestamp or _ahora()
    reopened = open_ifc(ifc_path)
    meshes = iter_meshes(reopened, include_ports=False, with_props=False)

    val_rep = validate_ifc(reopened, ids=include_ids, meshes=meshes)
    insp_rep = inspect_ifc(reopened, model, assembly=assembly, tolerances=tolerances, meshes=meshes)
    fault_rep = (fault_report.model_copy(deep=True) if fault_report is not None
                 else FaultReport(tag=model.tag_value, rev=model.rev))
    seen_ids = {flt.id for flt in fault_rep.faults}
    for flt in insp_rep.faults:
        if flt.id not in seen_ids:
            fault_rep.faults.append(flt)
            seen_ids.add(flt.id)

    ref_row, g11_res, g11_reason = evaluate_reference(meshes, artifact_id, reference_ifc, ts)
    if reference_uri is not None and ref_row.get("reference_uri") is not None:
        ref_row["reference_uri"] = reference_uri

    schema_valid = len(val_rep.schema_errors) == 0
    ids_valid = True if val_rep.ids is None else bool(val_rep.ids.get("status", False))
    g08_ok = schema_valid and val_rep.ok
    g09_ok = ids_valid
    g10_ok = insp_rep.passed
    # Los avisos de pesos no cambian la geometría: siguen en el informe de faltas, pero no retienen el IFC.
    bloqueantes = [f for f in fault_rep.blocking if f.rule not in NO_BLOQUEAN_IFC]
    if g08_ok and g09_ok and g10_ok and not bloqueantes:
        status = "VALIDATED"
    elif not (schema_valid and g10_ok):
        status = "REJECTED"
    else:
        status = "DRAFT"

    insp_rows = insp_rep.to_gold_rows(artifact_id, inspected_at=ts)
    for row in [ref_row, *insp_rows]:
        row["equipment_id"] = equipment_id
    controles = [
        ResultadoControl(codigo="G08", resultado="PASS" if g08_ok else "FAIL",
                         motivo="IFC_SCHEMA_OK" if g08_ok else "IFC_SCHEMA_ERROR"),
        ResultadoControl(codigo="G09", resultado="PASS" if g09_ok else "FAIL",
                         motivo="IDS_OK" if g09_ok else "IDS_FAILED"),
        ResultadoControl(codigo="G10", resultado="PASS" if g10_ok else "FAIL",
                         motivo="GEOMETRY_VERIFIED" if g10_ok else "GEOMETRY_MISMATCH"),
        ResultadoControl(codigo="G11", resultado=g11_res, motivo=g11_reason),
    ]
    return Validacion(
        artifact_id=artifact_id, equipment_id=equipment_id, status=status, schema_valid=schema_valid,
        ids_valid=ids_valid, controles=controles, ifc_inspections=insp_rows, reference_comparison=ref_row,
        fault_report=fault_rep, validation_report=val_rep, inspection_report=insp_rep,
    )


def guardar_validacion(db: Almacen, v: Validacion, *, informes: bool = True) -> None:
    """Deja el resultado en el almacén, en una transacción: G08/G09 y el estado en ``ifc_artifacts``, las mediciones
    de G10 en ``ifc_inspections`` (sustituye las de una validación anterior del mismo artefacto) y G11 en
    ``reference_comparisons``. Con ``informes``, sube ``faults.json`` (con los faults del inspector) y
    ``validacion.json`` (los controles, el informe de G08/G09 y el de G10) junto al IFC, en el bucket ``reports``."""
    arts = db.leer("ifc_artifacts", ["artifact_id", "uri"], igual={"artifact_id": v.artifact_id})
    if not arts:
        raise ValueError(f"ifc_artifacts {v.artifact_id} no existe: guarda antes la compilación")
    if informes:
        carpeta = str(arts[0]["uri"]).rsplit("/", 1)[0]
        resumen = {
            "artifact_id": v.artifact_id, "status": v.status,
            "controles": [c.model_dump() for c in v.controles],
            "validacion": json.loads(v.validation_report.model_dump_json()),
            "inspeccion": json.loads(v.inspection_report.model_dump_json()),
            "reference_comparison": v.reference_comparison,
        }
        with tempfile.TemporaryDirectory() as tmp:
            pares = []
            for nombre, contenido in (("faults.json", v.fault_report.model_dump_json(indent=1)),
                                      ("validacion.json", json.dumps(resumen, ensure_ascii=False, indent=1,
                                                                     default=str))):
                p = Path(tmp) / nombre
                p.write_text(contenido, encoding="utf-8")
                pares.append((p, f"{carpeta}/{nombre}"))
            db.subir_varios("reports", pares)
    with db.transaccion():
        db.actualizar("ifc_artifacts", [{"artifact_id": v.artifact_id, "schema_valid": v.schema_valid,
                                         "ids_valid": v.ids_valid, "status": v.status}], "artifact_id")
        db.borrar("ifc_inspections", igual={"artifact_id": v.artifact_id})
        db.guardar("ifc_inspections", v.ifc_inspections, ["artifact_id", "component_id", "check_code"],
                   actualizar="*")
        db.guardar("reference_comparisons", [v.reference_comparison], "artifact_id", actualizar="*")

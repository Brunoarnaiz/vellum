"""La tubería IFC de principio a fin sobre ficheros, sin almacén: JSON → IFC (fase 04) → G08–G11 (fase 05) → delta
con la revisión anterior (fase 06).

Es lo mismo que hace ``core.orquestador.ifc.proceso.procesar`` con una orden, pero lee el JSON de un fichero en vez
de ``validated_extractions`` y deja todo en una carpeta en vez de guardarlo: el IFC, el IFC de cambios, los informes
y un ``resumen.json``. Sirve para probar un JSON antes de cargarlo y para ver qué IFC saldría sin tocar Supabase.

Diferencias con el tramo del almacén: no hay metadatos de ``equipment`` ni de ``processing_profiles`` con los que
enriquecer el modelo (se compila el JSON tal cual, con la plantilla que declare) y la revisión anterior es la que se
pasa, no la última compilación validada del TAG.

Viene de hack-tc03: ``bundle`` de ``ga2model/cli.py`` (``compile_and_inspect_bundle`` de ``ga2model/ifc/tables.py``).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vellum.fase03_inferencia.reglas.motor import run_checks
from vellum.fase03_inferencia.validadores import validate_model
from vellum.fase04_motor_ifc.cambios import escribir_ifc_cambios, ifc_revision_anterior
from vellum.fase04_motor_ifc.compilacion import compilar, engine_version
from vellum.fase04_motor_ifc.entrada.carga import load_equipment_payload
from vellum.fase04_motor_ifc.geometria import build_assembly
from vellum.fase05_validacion_ifc.controles import validar
from vellum.fase06_revision.delta import comparar, delta_revision


@dataclass
class Paquete:
    """Lo que deja ``compilar_ficheros`` en ``carpeta``."""

    carpeta: Path
    artifact_id: str
    estado: str                                    # VALIDATED · DRAFT · REJECTED (como ifc_artifacts.status)
    controles: dict[str, str]                      # G08…G11 → resultado (motivo)
    ifc: Path
    ifc_cambios: Path | None = None
    informes: dict[str, Path] = field(default_factory=dict)
    validacion_ok: bool = False                    # G08 sin errores y G10 sin fallos
    faults_bloqueantes: int = 0

    def resumen(self) -> dict[str, Any]:
        return {"artifact_id": self.artifact_id, "estado": self.estado, "controles": self.controles,
                "validacion_ok": self.validacion_ok, "faults_bloqueantes": self.faults_bloqueantes,
                "ifc": str(self.ifc), "ifc_cambios": str(self.ifc_cambios) if self.ifc_cambios else None,
                "informes": {k: str(v) for k, v in self.informes.items()}}


def compilar_ficheros(modelo: str | Path, carpeta: str | Path, *, anterior: str | Path | None = None,
                      ifc_anterior: str | Path | None = None, referencia: str | Path | None = None,
                      schema: str = "IFC4", timestamp: str | None = None, ids: bool = True,
                      fase03: bool = True) -> Paquete:
    """Compila ``modelo`` (EquipmentModel o capa B) en ``carpeta`` y lo valida; con ``anterior`` (el JSON de la
    revisión anterior) también escribe el IFC de cambios y el delta. ``referencia`` es el IFC de referencia de G11 e
    ``ifc_anterior`` el IFC ya compilado de la revisión anterior (si no se da, se escribe desde su JSON)."""
    out = Path(carpeta)
    out.mkdir(parents=True, exist_ok=True)
    model, plantilla = load_equipment_payload(Path(modelo))
    previo = load_equipment_payload(Path(anterior))[0] if anterior else None
    comp = compilar(
        model,
        snapshot_id=f"{model.tag_value}_rev{model.rev}",
        out_dir=out / "ifc",
        schema=schema,
        timestamp=timestamp,
        ifc_template=plantilla,
        compiler_version=engine_version(),
        validacion=validate_model(model) if fase03 else None,
        comprobaciones=run_checks(model, include_validators=False) if fase03 else None,
        previous_model=previo,
        revision_delta=delta_revision(previo, model) if previo is not None else None,
    )
    v = validar(comp.ifc_path, comp.model, comp.assembly, artifact_id=comp.artifact_id,
                fault_report=comp.fault_report, reference_ifc=referencia, include_ids=ids,
                timestamp=comp.created_at)
    paquete = Paquete(
        carpeta=out, artifact_id=comp.artifact_id, estado=v.status,
        controles={c.codigo: f"{c.resultado} ({c.motivo})" for c in v.controles},
        ifc=Path(comp.ifc_path), validacion_ok=v.validation_passed and v.inspection_report.passed,
        faults_bloqueantes=len(v.fault_report.blocking))

    informe = out / "validacion.md"
    informe.write_text("\n\n".join([
        f"# {model.tag_value} rev {model.rev} · {comp.artifact_id} · {v.status}",
        "| Control | Resultado |\n|---|---|\n" + "\n".join(f"| {k} | {r} |" for k, r in paquete.controles.items()),
        v.validation_report.to_markdown(), v.inspection_report.to_markdown(), v.fault_report.to_markdown(),
    ]) + "\n", encoding="utf-8")
    paquete.informes["validacion"] = informe

    if previo is not None:
        paquete.ifc_cambios = escribir_ifc_cambios(comp, v.fault_report)
        delta = comparar(
            comp.model, previo, comp.revision_delta,
            ifc=comp.ifc_path,
            ifc_previo=ifc_revision_anterior(comp, ifc_anterior),
            assembly=build_assembly(comp.model),
            artifact_id=comp.artifact_id,
            previous_artifact_id=None,
            carpeta=comp.uri.rsplit("/", 1)[0],
            compared_at=comp.created_at,
            diff_ifc_uri=comp.diff_uri,
            out_dir=out / "delta",
        )
        paquete.informes.update({f"delta/{k}": Path(p) for k, p in delta.ficheros.items()})

    (out / "resumen.json").write_text(json.dumps(paquete.resumen(), ensure_ascii=False, indent=1) + "\n",
                                      encoding="utf-8")
    return paquete

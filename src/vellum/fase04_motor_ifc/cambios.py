"""IFC de cambios y IFC de la revisión anterior, para comparar una compilación con la revisión anterior del equipo.

* ``escribir_ifc_cambios``: ``model_diff.ifc`` junto al IFC (clave ``<snapshot_id>/<artifact_id>/model_diff.ifc`` en el
  bucket ``ifc``), con lo añadido en verde, lo modificado en ámbar y lo eliminado en rojo fantasma. Se escribe con el
  informe de faults ya validado (el de la fase 05 incluye los del inspector), como en el original.
* ``ifc_revision_anterior``: el IFC de la revisión anterior para el diff IFC↔IFC de la fase 06. El de su artefacto si
  se tiene; si no, uno escrito en memoria desde su modelo.

Las dos necesitan una ``Compilacion`` con revisión anterior (``compilar_version(..., revision_anterior=…)``).

Viene de hack-tc03: la parte de ``compile_and_inspect_bundle`` (``ga2model/ifc/tables.py``) que escribía
``model_diff.ifc`` y el IFC anterior cuando había ``previous_model``.
"""
from __future__ import annotations

from pathlib import Path

import ifcopenshell

from vellum.core.contrato.faults import FaultReport

from .compilacion import Compilacion
from .geometria import build_assembly
from .ifc import write_ifc


def _anterior(comp: Compilacion):
    if comp.previous_model is None:
        raise ValueError("la compilación no tiene revisión anterior (compilar_version(..., revision_anterior=…))")
    return comp.previous_model


def escribir_ifc_cambios(comp: Compilacion, fault_report: FaultReport | None = None) -> Path:
    """Escribe ``model_diff.ifc`` y deja su ruta y su clave en ``comp`` (``guardar_compilacion`` lo sube).

    ``fault_report``: el de la validación (fase 05); sin él, el de la compilación."""
    anterior = _anterior(comp)
    if comp.revision_delta is None:
        raise ValueError("la compilación no tiene delta con la revisión anterior (falta diferenciar)")
    path = Path(comp.ifc_path).with_name("model_diff.ifc")
    write_ifc(
        comp.model,
        path,
        schema=comp.ifc_schema,
        geometry=comp.geometry,
        origin=comp.origin,
        timestamp=comp.timestamp,
        assembly=comp.assembly,
        fault_report=fault_report or comp.fault_report,
        revision_delta=comp.revision_delta,
        highlight_diff=True,
        previous_assembly=build_assembly(anterior, origin=comp.origin),
    )
    comp.diff_ifc_path = str(path)
    comp.diff_uri = f"{comp.uri.rsplit('/', 1)[0]}/model_diff.ifc"
    return path


def ifc_revision_anterior(comp: Compilacion, ifc_previo: str | Path | None = None) -> ifcopenshell.file:
    """El IFC de la revisión anterior: ``ifc_previo`` si existe; si no, escrito en memoria desde su modelo."""
    anterior = _anterior(comp)
    if ifc_previo and Path(ifc_previo).exists():
        return ifcopenshell.open(str(ifc_previo))
    return write_ifc(anterior, None, schema=comp.ifc_schema, geometry=comp.geometry, origin=comp.origin,
                     timestamp=comp.timestamp, assembly=build_assembly(anterior, origin=comp.origin))

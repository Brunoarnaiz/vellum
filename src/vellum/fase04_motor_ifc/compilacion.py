"""Compilación: una versión del JSON definitivo → IFC4 en borrador, su fila en ``ifc_artifacts`` y el mapa de
componentes en ``ifc_component_map``.

El IFC sale en estado ``DRAFT`` y sin resultado de G08/G09 (``schema_valid`` e ``ids_valid`` nulos): los controles de
la fase 05 lo validan después y cambian su estado. Para validarlo, la fase 05 necesita lo que deja ``Compilacion``
(el modelo, el ``Assembly`` esperado y el informe de faults), que le pasa quien encadena las fases.

El fichero se guarda en el bucket ``ifc`` con la clave ``<snapshot_id>/<artifact_id>/model.ifc`` (es lo que va en
``ifc_artifacts.uri``) y los informes en ``reports`` bajo la misma carpeta: ``equipment.json``, ``faults.json``,
``ifc_component_map.json`` y ``piping_ports.json``.

Con revisión anterior, el delta (``RevisionDelta``) lo calcula la fase 06 y entra por ``diferenciar``: se escribe en
el IFC y la revisión anterior entra en ``artifact_id``. El IFC de cambios (``model_diff.ifc``, junto al IFC) lo
escribe ``cambios.escribir_ifc_cambios`` cuando la fase 05 ya validó, como en el original.

Viene de hack-tc03: la parte de compilación de ``compile_and_inspect_bundle`` (``ga2model/ifc/tables.py``),
``_compile_job`` del notebook ``11_12_ifc_pipeline.py`` y ``engine_version`` de ``ga2model/ifc/queue_worker.py``.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import tempfile
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import ifcopenshell
from pydantic import BaseModel, ConfigDict

from vellum import __version__
from vellum.core.almacen import Almacen
from vellum.core.contrato import esquema as S
from vellum.core.contrato.faults import Fault, FaultReport

from .entrada import enrich_equipment_from_bronze, leer_metadatos, leer_version, load_equipment_payload
from .faults import detect_faults
from .geometria import Assembly, build_assembly
from .ifc import export_component_map, export_piping_ports, write_ifc

# Lo que cambia el IFC o su validación: si cambia cualquiera de estos ficheros, cambia la versión del motor. Además
# del motor y los controles, los validadores y reglas de la fase 03 (sus faults van al IFC), el delta de la fase 06
# (va al IFC de una revisión con anterior) y el tramo IFC del orquestador que los encadena.
_CARPETAS_MOTOR = ("core/contrato", "core/normas", "core/orquestador/ifc", "fase03_inferencia/validadores",
                   "fase03_inferencia/reglas", "fase04_motor_ifc", "fase05_validacion_ifc", "fase06_revision/delta")
_ENGINE_PATTERNS = ("*.py", "*.ids", "*.yaml", "*.json")


def engine_version(root: Path | None = None, label: str | None = None) -> str:
    """Versión del motor: ``vellum.__version__`` + huella del código que compila y valida el IFC.

    Con la huella, cualquier cambio en la geometría, el escritor, el inspector, las normas o el IDS da otra versión
    (y otro ``artifact_id``) sin depender de que alguien suba ``__version__``. Los saltos de línea se normalizan
    (CRLF = LF) para que el mismo commit dé la misma huella en cualquier sistema. ``label`` fuerza una recompilación
    completa sin cambiar código (por ejemplo, tras cambiar un equipo o un IFC de referencia).
    """
    root = root or Path(__file__).resolve().parents[1]
    files = sorted({p for carpeta in _CARPETAS_MOTOR for pat in _ENGINE_PATTERNS
                    for p in (root / carpeta).rglob(pat) if "__pycache__" not in p.parts})
    h = hashlib.sha256()
    for p in files:
        h.update(p.relative_to(root).as_posix().encode("utf-8") + b"\0")
        h.update(p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    version = f"{__version__}+{h.hexdigest()[:12]}"
    return f"{version}+{label}" if label else version


class Compilacion(BaseModel):
    """Lo que deja una compilación: el IFC, sus filas y lo que necesita la fase 05 para validarlo."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    ifc_path: str                         # fichero local
    uri: str                              # clave en el bucket ifc
    artifact_id: str
    snapshot_id: str
    created_at: str                       # momento de compilación (ISO con zona)
    ifc_artifact: dict[str, Any]          # fila de ifc_artifacts (DRAFT, sin G08/G09)
    ifc_component_map: list[dict[str, Any]]
    piping_ports: list[dict[str, Any]]
    fault_report: FaultReport
    model: S.EquipmentModel               # el modelo compilado (ya enriquecido)
    assembly: Assembly                    # la geometría esperada: la usa G10
    ifc_template: str | None = None
    origin: str = "datum"
    timestamp: str = ""                   # el que va en la cabecera del IFC (lo reutiliza el IFC de cambios)
    ifc_schema: str = "IFC4"
    geometry: str = "parametric"
    previous_model: S.EquipmentModel | None = None   # revisión anterior, si la hay
    revision_delta: Any = None            # RevisionDelta de la fase 06 escrito en el IFC
    diff_ifc_path: str | None = None      # model_diff.ifc local (cambios.escribir_ifc_cambios)
    diff_uri: str | None = None           # su clave en el bucket ifc


def _ts_utc(ts: str) -> str:
    return f"{ts}+00:00" if len(ts) == 19 and not ts.endswith("Z") and "+" not in ts else ts


def compilar(
    model: S.EquipmentModel | dict[str, Any] | str | Path,
    *,
    snapshot_id: str,
    out_dir: str | Path,
    extraction_id: str | None = None,
    schema: str = "IFC4",
    origin: str = "datum",
    geometry: str = "parametric",
    timestamp: str | None = None,
    ifc_template: str | None = None,
    equipment_id: str | None = None,
    compiler_version: str | None = None,
    validacion: Any = None,
    comprobaciones: Iterable[Any] | None = None,
    extra_faults: list[Fault] | None = None,
    revision_delta: Any = None,
    previous_content_hash: str | None = None,
    previous_model: S.EquipmentModel | None = None,
) -> Compilacion:
    """Compila el IFC determinista y prepara sus filas. No toca el almacén (eso es ``guardar_compilacion``).

    ``validacion`` y ``comprobaciones``: resultados ya ejecutados de los validadores y las reglas de la fase 03 (ver
    ``faults.detect_faults``). ``compiler_version`` (p. ej. ``engine_version()``) entra en ``artifact_id`` y en
    ``ifc_artifacts.compiler_version``: recompilar con un motor nuevo da otro artefacto. Con revisión anterior
    (``previous_model``), su ``content_hash`` entra en ``artifact_id`` (o ``previous_content_hash`` si solo se tiene
    el hash) y ``revision_delta`` (el diff de la fase 06) se escribe en el IFC, como en el original."""
    model, model_tpl = load_equipment_payload(model)
    effective_tpl = ifc_template or model_tpl

    ts = timestamp or model.extraction.created_at or "2026-11-25T00:00:00"
    ts_utc = _ts_utc(ts)
    chash = S.content_hash(model)
    seed_ver = compiler_version or __version__
    comp_ver = compiler_version or f"vellum-{__version__}"
    seed = f"{snapshot_id}|{chash}|{schema}|{seed_ver}"
    if previous_model is not None and previous_content_hash is None:
        previous_content_hash = S.content_hash(previous_model)
    if previous_content_hash is not None:
        seed = f"{seed}|prev:{previous_content_hash}"
    artifact_id = hashlib.sha256(seed.encode()).hexdigest()[:16]

    fault_rep = detect_faults(model, validacion=validacion, comprobaciones=comprobaciones)
    if extra_faults:
        seen_ids = {flt.id for flt in fault_rep.faults}
        for flt in extra_faults:
            if flt.id not in seen_ids:
                fault_rep.faults.append(flt)
                seen_ids.add(flt.id)

    asm = build_assembly(model, origin=origin, ifc_template=effective_tpl)
    uri = f"{snapshot_id}/{artifact_id}/model.ifc"
    ifc_path = Path(out_dir) / uri
    write_ifc(model, ifc_path, schema=schema, geometry=geometry, origin=origin, timestamp=ts, assembly=asm,
              fault_report=fault_rep, revision_delta=revision_delta)
    file_sha256 = hashlib.sha256(ifc_path.read_bytes()).hexdigest()

    reopened = ifcopenshell.open(str(ifc_path))        # el mapa sale del fichero escrito, no de la memoria
    comp_map = export_component_map(reopened, artifact_id)
    for row in comp_map:
        row["equipment_id"] = equipment_id
    ifc_artifact = {
        "artifact_id": artifact_id,
        "equipment_id": equipment_id,
        "snapshot_id": snapshot_id,
        "extraction_id": extraction_id or snapshot_id,
        "tag": model.tag_value,
        "rev": str(model.rev),
        "uri": uri,
        "sha256": file_sha256,
        "ifc_schema": schema,
        "compiler_version": comp_ver,
        "schema_valid": None,
        "ids_valid": None,
        "status": "DRAFT",
        "created_at": ts_utc,
    }
    return Compilacion(
        ifc_path=str(ifc_path), uri=uri, artifact_id=artifact_id, snapshot_id=snapshot_id, created_at=ts_utc,
        ifc_artifact=ifc_artifact, ifc_component_map=comp_map, piping_ports=export_piping_ports(reopened),
        fault_report=fault_rep, model=model, assembly=asm, ifc_template=effective_tpl, origin=origin,
        timestamp=ts, ifc_schema=schema, geometry=geometry, previous_model=previous_model,
        revision_delta=revision_delta,
    )


def guardar_compilacion(db: Almacen, comp: Compilacion, *, informes: bool = True) -> None:
    """Sube el IFC (bucket ``ifc``, con el IFC de cambios si se escribió) y los informes (bucket ``reports``) y guarda
    sus filas en una transacción.

    Recompilar el mismo artefacto lo deja otra vez en DRAFT y sin G08/G09 hasta que la fase 05 vuelva a validarlo."""
    db.subir("ifc", comp.uri, Path(comp.ifc_path), tipo="application/x-step")
    if comp.diff_ifc_path and comp.diff_uri:
        db.subir("ifc", comp.diff_uri, Path(comp.diff_ifc_path), tipo="application/x-step")
    if informes:
        carpeta = comp.uri.rsplit("/", 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            pares = []
            for nombre, contenido in (
                ("equipment.json", comp.model.model_dump_json(indent=1)),
                ("faults.json", comp.fault_report.model_dump_json(indent=1)),
                ("ifc_component_map.json", json.dumps(comp.ifc_component_map, ensure_ascii=False, indent=1)),
                ("piping_ports.json", json.dumps(comp.piping_ports, ensure_ascii=False, indent=1)),
            ):
                p = Path(tmp) / nombre
                p.write_text(contenido, encoding="utf-8")
                pares.append((p, f"{carpeta}/{nombre}"))
            db.subir_varios("reports", pares)
    with db.transaccion():
        db.guardar("ifc_artifacts", [comp.ifc_artifact], "artifact_id", actualizar="*")
        db.guardar("ifc_component_map", comp.ifc_component_map, ["artifact_id", "component_id"], actualizar="*")


def compilar_version(
    db: Almacen,
    source_table: str,
    json_id: str,
    *,
    json_sha256: str | None = None,
    out_dir: str | Path | None = None,
    schema: str = "IFC4",
    compiler_version: str | None = None,
    timestamp: str | None = None,
    validar: Callable[[S.EquipmentModel], Any] | None = None,
    comprobar: Callable[[S.EquipmentModel], Iterable[Any]] | None = None,
    guardar: bool = True,
    revision_anterior: S.EquipmentModel | None = None,
    diferenciar: Callable[[S.EquipmentModel, S.EquipmentModel], Any] | None = None,
) -> Compilacion:
    """Compila una versión guardada (VALIDATED o MODIFIED) y, con ``guardar``, deja el IFC y sus filas en el almacén.

    ``snapshot_id`` es el ``json_id`` de la versión y ``extraction_id`` su JSON original. La plantilla IFC sale del
    JSON o, si no la trae, del perfil del equipo. ``validar`` y ``comprobar`` son los validadores y las reglas de la
    fase 03 (se ejecutan sobre el modelo ya enriquecido): los pasa quien encadena las fases.

    ``revision_anterior`` es el modelo de la revisión anterior ya compilada (tal como se leyó, sin enriquecer) y
    ``diferenciar(anterior, modelo)`` el delta de la fase 06 (``delta_revision``): el delta se calcula sobre el modelo enriquecido y
    se escribe en el IFC."""
    ver = leer_version(db, source_table, json_id, json_sha256)
    eq_meta, prof_meta = leer_metadatos(db, equipment_id=ver.equipment_id, tag=ver.tag or ver.model.tag_value,
                                        profile_id=ver.profile_id)
    model, prof_tpl = enrich_equipment_from_bronze(ver.model, equipment_meta=eq_meta, profile_meta=prof_meta)
    ts = timestamp or dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    comp = compilar(
        model,
        snapshot_id=ver.json_id,
        extraction_id=ver.validated_extraction_id,
        out_dir=out_dir or tempfile.mkdtemp(prefix="vellum-ifc-"),
        schema=schema,
        timestamp=ts,
        ifc_template=ver.template or prof_tpl,
        equipment_id=ver.equipment_id or (eq_meta or {}).get("equipment_id"),
        compiler_version=compiler_version or engine_version(),
        validacion=validar(model) if validar is not None else None,
        comprobaciones=comprobar(model) if comprobar is not None else None,
        previous_model=revision_anterior,
        revision_delta=(diferenciar(revision_anterior, model)
                        if revision_anterior is not None and diferenciar is not None else None),
    )
    if guardar:
        guardar_compilacion(db, comp)
    return comp

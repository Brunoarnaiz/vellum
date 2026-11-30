"""Una pasada del tramo IFC: de las versiones del JSON definitivo al IFC publicado en ``ifc_models``.

1. ``extracted_fields`` de las versiones que no lo tengan (fase 04, ``campos``).
2. Las órdenes pendientes para esta versión del motor y este esquema, en orden (``ordenes.pendientes``).
3. Cada orden: compilar, validar, comparar y guardar (``proceso.procesar``). Un fallo no para a las demás.
4. Refrescar la publicación de todos los equipos y revisiones (fase 05, ``publicar``): publica la compilación vigente
   que pasó los controles y retira la de las versiones invalidadas o sustituidas. Va después de la cola, como en el
   original.

Viene de hack-tc03: ``run`` del notebook ``11_12_ifc_pipeline.py`` (``enqueue_missing`` + ``run_worker`` +
``_refresh_publication``), sin cola ni Spark.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from vellum.core.almacen import Almacen
from vellum.fase04_motor_ifc import campos as campos_
from vellum.fase04_motor_ifc.compilacion import engine_version as version_motor
from vellum.fase05_validacion_ifc.publicacion import publicar as publicar_

from .ordenes import pendientes
from .proceso import Resultado, procesar


def pares_publicables(db: Almacen) -> list[tuple[str, str]]:
    """Todos los (equipo, revisión) con alguna versión del JSON o con un IFC publicado: los que hay que refrescar."""
    validas = db.leer("validated_extractions", ["validated_extraction_id", "equipment_id", "rev"])
    eq_de = {v["validated_extraction_id"]: v.get("equipment_id") for v in validas}
    pares = {(v.get("equipment_id"), str(v.get("rev"))) for v in validas}
    pares |= {(m.get("equipment_id") or eq_de.get(m["validated_extraction_id"]), str(m.get("rev")))
              for m in db.leer("modified_extractions", ["validated_extraction_id", "equipment_id", "rev"])}
    pares |= {(m["equipment_id"], str(m["rev"])) for m in db.leer("ifc_models", ["equipment_id", "rev"])}
    return sorted((eq, rev) for eq, rev in pares if eq and rev not in ("None", ""))


def refrescar_publicacion(db: Almacen, pares: Iterable[tuple[str, str]] | None = None) -> list[dict[str, Any]]:
    """Publica o retira el IFC de cada (equipo, revisión); sin ``pares``, de todos (``REFRESH_SQL``)."""
    return [{"equipment_id": eq, "rev": rev, **publicar_(db, eq, rev)}
            for eq, rev in (pares if pares is not None else pares_publicables(db))]


def _linea(r: Resultado) -> str:
    fin = (f"{r.artifact_id} {r.artifact_status}" + (f" Δ {r.diff_id}" if r.diff_id else "")
           if r.status == "SUCCEEDED" else f"{r.error_type}: {(r.detail or '')[:120]}")
    return f"   {r.ifc_job_id}  {r.json_id or '-':<40}  {r.status:<9}  {fin}"


def ejecutar(db: Almacen, *, engine_version: str | None = None, label: str | None = None, ifc_schema: str = "IFC4",
             tags: Iterable[str] | None = None, json_id: str | None = None, todas: bool = False,
             limite: int | None = None, campos: bool = True, publicar: bool = True, fase03: bool = True,
             out_dir: str | Path | None = None, timestamp: str | None = None,
             log: Callable[[str], None] = print) -> dict[str, Any]:
    """Una pasada del tramo IFC. Devuelve el resumen: motor, órdenes, resultados y publicación.

    ``todas`` recompila también lo ya compilado por este motor; ``label`` fuerza otra versión del motor sin cambiar
    código (``engine_version(label=…)``), y con ella una recompilación completa."""
    ev = engine_version or version_motor(label=label)
    resumen: dict[str, Any] = {"engine_version": ev, "ifc_schema": ifc_schema}
    if campos:
        res = campos_.rellenar(db, log=log)
        resumen["campos"] = {k: res[k] for k in ("pendientes", "desglosadas") if k in res} | {
            "errores": len(res.get("errores") or [])}
    ordenes = pendientes(db, engine_version=ev, ifc_schema=ifc_schema, tags=tags, json_id=json_id, todas=todas)
    ordenes = ordenes[:limite] if limite else ordenes
    log(f"Motor {ev} ({ifc_schema}): {len(ordenes)} órdenes")
    resultados = []
    for i, orden in enumerate(ordenes):
        r = procesar(db, orden, out_dir=Path(out_dir) / str(i) if out_dir else None, timestamp=timestamp,
                     fase03=fase03)
        log(_linea(r))
        resultados.append(r)
    resumen["ordenes"] = len(ordenes)
    resumen["conteo"] = dict(Counter(r.status for r in resultados))
    resumen["resultados"] = [asdict(r) for r in resultados]
    if publicar:
        pub = refrescar_publicacion(db)
        resumen["publicacion"] = pub
        log(f"Publicados: {sum(1 for p in pub if p['publicado'])} de {len(pub)} equipos y revisiones")
    return resumen

"""Línea de comandos del tramo IFC (``python -m vellum ifc …``): versión del JSON → IFC validado → ``ifc_models``.

    version   [--label L]                                versión del motor (código + etiqueta)
    ordenes   [--tag TAG ...] [--all] [--schema S]       qué se compilaría: las versiones sin compilar por este motor
    run       [--tag TAG ...] [--json-id ID] [--all] [--limit N] [--schema S] [--label L]
              [--sin-campos] [--sin-publicar]            compila, valida, compara y publica las pendientes
    status    [--tag TAG ...]                            versiones, compilaciones por estado y lo publicado
    publicar                                             refresca ifc_models sin compilar nada

Opción común: ``--almacen supabase | local | local:<carpeta>`` (por defecto VELLUM_ALMACEN o supabase).

Por defecto ``run`` solo compila las versiones del JSON que no tienen un IFC validado por esta versión del motor: si
cambia el código del motor (o se pasa ``--label``), la versión cambia y se recompila todo. ``--all`` recompila
también lo ya compilado.

Viene de hack-tc03: los widgets del notebook ``11_12_ifc_pipeline.py`` (``ifc_job_id`` → ``--json-id``,
``max_jobs`` → ``--limit``, ``recompile_label`` → ``--label``, ``ifc_schema`` → ``--schema``).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter

from vellum.core.almacen import Almacen, AlmacenError, conectar
from vellum.fase04_motor_ifc.compilacion import engine_version

from .ciclo import ejecutar, refrescar_publicacion
from .ordenes import pendientes, versiones


def _version(db: Almacen | None, args) -> int:
    print(engine_version(label=args.label))
    return 0


def _ordenes(db: Almacen, args) -> int:
    ev = engine_version(label=args.label)
    ords = pendientes(db, engine_version=ev, ifc_schema=args.schema, tags=args.tag or None, todas=args.all)
    print(f"Motor {ev} ({args.schema}): {len(ords)} órdenes")
    for o in ords:
        print(f"   {o['ifc_job_id']}  {o['source_table']:<9}  {o['json_id']:<40}  {o.get('tag') or '-'} "
              f"rev {o.get('rev')}")
    return 0


def _run(db: Almacen, args) -> int:
    res = ejecutar(db, label=args.label, ifc_schema=args.schema, tags=args.tag or None, json_id=args.json_id,
                   todas=args.all, limite=args.limit, campos=not args.sin_campos, publicar=not args.sin_publicar)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=1, default=str))
    return 1 if res["conteo"].get("FAILED") else 0


def _status(db: Almacen, args) -> int:
    ev = engine_version(label=args.label)
    tags = set(args.tag) if args.tag else None
    vers = [v for v in versiones(db) if tags is None or v.get("tag") in tags]
    pend = pendientes(db, engine_version=ev, ifc_schema=args.schema, tags=tags)
    arts = [a for a in db.leer("ifc_artifacts", ["tag", "status", "compiler_version", "ifc_schema"])
            if (tags is None or a.get("tag") in tags) and a.get("ifc_schema") == args.schema]
    estado = Counter(a["status"] for a in arts if a.get("compiler_version") == ev)
    publicados = [m for m in db.leer("ifc_models", ["equipment_id", "tag", "rev", "artifact_id", "status"])
                  if tags is None or m.get("tag") in tags]
    print(f"Motor {ev} ({args.schema})")
    print(f"   versiones del JSON compilables: {len(vers)} · pendientes para este motor: {len(pend)}")
    print("   compilaciones de este motor: "
          + (", ".join(f"{k} {n}" for k, n in sorted(estado.items())) or "ninguna")
          + f" · de motores anteriores: {sum(1 for a in arts if a.get('compiler_version') != ev)}")
    print(f"   publicados en ifc_models: {len(publicados)}")
    for m in sorted(publicados, key=lambda m: (m.get("tag") or "", str(m.get("rev")))):
        print(f"      {m.get('tag'):<20} rev {m.get('rev'):<4} {m['artifact_id']}")
    return 0


def _publicar(db: Almacen, args) -> int:
    pub = refrescar_publicacion(db)
    for p in pub:
        print(f"   {p['equipment_id']:<20} rev {p['rev']:<4} "
              + (f"publicado {p['artifact_id']}" if p["publicado"] else f"sin publicar: {p['motivo']}"))
    print(f"Publicados: {sum(1 for p in pub if p['publicado'])} de {len(pub)}")
    return 0


COMMANDS = {"version": _version, "ordenes": _ordenes, "run": _run, "status": _status, "publicar": _publicar}


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="vellum ifc", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--almacen", help="supabase · local · local:<carpeta> (por defecto VELLUM_ALMACEN o supabase)")
    sub = ap.add_subparsers(dest="command", required=True)
    comunes = argparse.ArgumentParser(add_help=False)
    comunes.add_argument("--label", help="etiqueta que se añade a la versión del motor (fuerza recompilar)")
    comunes.add_argument("--schema", default="IFC4", choices=["IFC4", "IFC4X3"])
    comunes.add_argument("--tag", action="append", help="solo este TAG (repetible)")
    sub.add_parser("version", parents=[comunes], help="versión del motor")
    s = sub.add_parser("ordenes", parents=[comunes], help="órdenes pendientes")
    s.add_argument("--all", action="store_true", help="también las ya compiladas por este motor")
    s = sub.add_parser("run", parents=[comunes], help="compila, valida, compara y publica")
    s.add_argument("--all", action="store_true", help="recompila también lo ya compilado por este motor")
    s.add_argument("--json-id", help="solo la versión del JSON con este id (validated o modification)")
    s.add_argument("--limit", type=int, help="como mucho N órdenes")
    s.add_argument("--sin-campos", action="store_true", help="no rellena extracted_fields")
    s.add_argument("--sin-publicar", action="store_true", help="no refresca ifc_models")
    s.add_argument("--json", action="store_true", help="resumen en JSON al final")
    sub.add_parser("status", parents=[comunes], help="estado del tramo IFC")
    sub.add_parser("publicar", help="refresca ifc_models")
    return ap


def main(argv: list[str] | None = None, db: Almacen | None = None) -> int:
    """``db``: un almacén ya abierto (tests); si no, el de --almacen o VELLUM_ALMACEN."""
    args = build_parser().parse_args(argv)
    if args.command == "version":
        return _version(None, args)
    own = db is None
    try:
        db = db or conectar(args.almacen)
        return COMMANDS[args.command](db, args)
    except AlmacenError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    finally:
        if own and db is not None:
            db.cerrar()

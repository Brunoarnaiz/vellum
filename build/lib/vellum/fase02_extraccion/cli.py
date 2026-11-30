"""Línea de comandos de la fase 02 (``python -m vellum extraccion …``): extractor determinista → JSON crudo (capa A).

    ordenes   [--tag TAG ...] [--all]                  qué se extraería: una orden por equipo y revisión del GA
    run       [--tag TAG ...] [--all] [--limit N] [--dry-run]
                                                       ejecuta las pendientes → extractions (+ copia en Storage)
    status    [--tag TAG ...]                          extracciones por estado y equipos sin extracción vigente
    show      --tag TAG [--rev N] [--json]             lecturas de la extracción vigente
    evaluate  [--truth DIR] [--out INFORME.md]         frente a la verdad leída a mano (fuera de git)

Opción común: ``--almacen supabase | local | local:<carpeta>`` (por defecto VELLUM_ALMACEN o supabase).

Por defecto ``run`` solo extrae los equipos y revisiones con un GA preprocesado y sin extracción vigente: subir la
versión del extractor no reextrae todo sola. ``--all`` reextrae lo que no tenga su extracción con la versión y los
documentos de hoy (y deja SUPERSEDED las anteriores).

Viene de hack-tc03: ``extract/cli.py`` sin ``evidence`` y ``equipment`` (eso es la fase 01) ni ``jobs`` (las órdenes se
calculan al vuelo; la cola llega con el orquestador).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from vellum.core.almacen import Almacen, AlmacenError, conectar

from . import extraccion as X
from . import ordenes as O


def _jobs(db: Almacen, args) -> list[dict]:
    jobs = O.ordenes(db, tags=args.tag or None)
    for e in O.sin_perfil(db, tags=args.tag or None):
        print(f"   · {e['tag']}: sin perfil de procesado (clasifícalo: python -m vellum ingesta classify)")
    return jobs


def cmd_ordenes(db: Almacen, args) -> int:
    jobs = _jobs(db, args)
    pend = {j["job_id"] for j in X.pendientes(db, jobs, todas=args.all)}
    print(f"{len(jobs)} órdenes · {len(pend)} pendientes{' (--all)' if args.all else ''}")
    for j in jobs:
        estado = "pendiente" if j["job_id"] in pend else ("GA sin preprocesar" if j.get("ga_status") != "PREPROCESSED"
                                                         else "hecha")
        docs = " ".join(f"{k[:-7].upper()}" for k in ("hdm_doc_id", "vesor_doc_id", "estructura_doc_id") if j.get(k))
        print(f"   {j['tag']:10} rev{j['rev']} {j['job_type']:8} {j['profile_id']:14} {estado:18} GA {docs:16} "
              f"{', '.join(j['warnings'])}")
    return 0


def cmd_run(db: Almacen, args) -> int:
    from .determinista import DeterministicExtractor
    jobs = X.pendientes(db, _jobs(db, args), todas=args.all)
    if args.limit:
        jobs = jobs[:args.limit]
    if not jobs:
        print("Nada que extraer (todas las órdenes tienen su extracción; --all para reextraer con esta versión).")
        return 0
    print(f"{len(jobs)} órdenes por extraer en {db.descripcion}{' (simulación: no se escribe nada)' if args.dry_run else ''}")
    done = X.run(db, jobs, DeterministicExtractor(), write=not args.dry_run)
    c = Counter(r["status"] for r in done)
    print(f"{len(done)} órdenes: " + " · ".join(f"{k}={v}" for k, v in sorted(c.items())))
    if c.get("EXTRACTED") and not args.dry_run:
        print("Siguiente paso: la inferencia (fase 03).")
    return 0 if not c.get("FAILED") else 1


def cmd_status(db: Almacen, args) -> int:
    print(f"Almacén {db.descripcion}")
    rows = db.leer("extractions", ["tag", "rev", "status", "extractor_version", "n_fields", "n_required_missing",
                                   "class_seen", "equipment_id", "created_at"],
                   **({"en": {"tag": args.tag}} if args.tag else {}))
    print(f"   extractions {len(rows):>6}")
    for (st, n) in sorted(Counter(r["status"] for r in rows).items(), key=lambda x: str(x[0])):
        print(f"      {st or '-':12} {n}")
    eq = {e["equipment_id"]: e for e in db.leer("equipment", ["equipment_id", "tag", "equipment_class"])}
    for r in sorted(X.vigentes(db, args.tag or None), key=lambda r: (r["tag"], r["rev"])):
        cls = (eq.get(r.get("equipment_id")) or {}).get("equipment_class")
        aviso = f"  ⚠ el plano parece {r['class_seen']}, clasificado como {cls}" \
            if r.get("class_seen") and cls and r["class_seen"] != cls else ""
        print(f"   {r['tag']:10} rev{r['rev']} {r['status']:9} {r['extractor_version']:20} {r['n_fields']:>4} lecturas"
              f" · faltan {r['n_required_missing']} obligatorios{aviso}")
    pend = X.pendientes(db, O.ordenes(db, tags=args.tag or None))
    if pend:
        print(f"   {len(pend)} órdenes pendientes: python -m vellum extraccion run")
    return 0


def cmd_show(db: Almacen, args) -> int:
    cands = [r for r in X.vigentes(db, [args.tag]) if args.rev is None or int(r["rev"]) == args.rev]
    if not cands:
        print(f"No hay extracción vigente de {args.tag}" + (f" rev{args.rev}" if args.rev is not None else ""),
              file=sys.stderr)
        return 1
    r = max(cands, key=lambda r: int(r["rev"]))
    if args.json:
        print(json.dumps(r["payload"], ensure_ascii=False, indent=1, default=str))
        return 0
    print(f"{r['tag']} rev{r['rev']} · {r['extraction_id']} · {r['extractor_version']} · {r['n_fields']} lecturas")
    for x in sorted(r["payload"]["readings"], key=lambda x: (x["entity"], x["key"], x["field"])):
        val = x["value"] if x["value"] is not None else (x["text"] if x["text"] is not None else x["state"])
        print(f"   {x['entity']:11} {x['key']:10} {x['field']:18} {str(val):>14} {x.get('unit') or '':4} "
              f"{x['method']:12} {x['conf']:.2f}  «{(x.get('raw') or '')[:50]}»")
    return 0


def cmd_evaluate(db: Almacen, args) -> int:
    from .evaluacion import TRUTH_DIR, evaluate_store
    truth = Path(args.truth).expanduser() if args.truth else TRUTH_DIR
    if not truth.is_dir():
        print(f"No existe la carpeta de la verdad {truth} (--truth o VELLUM_DATOS/verdad)", file=sys.stderr)
        return 2
    text = evaluate_store(db, truth)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"Informe en {args.out}")
    print(text)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m vellum extraccion",
                                 description="Fase 02: extractor determinista → JSON crudo (capa A) en extractions")
    ap.add_argument("--almacen", help="supabase · local · local:<carpeta> (por defecto VELLUM_ALMACEN o supabase)")
    sub = ap.add_subparsers(dest="command", required=True)
    o = sub.add_parser("ordenes", help="órdenes que salen de documents y equipment, y cuáles están pendientes")
    o.add_argument("--tag", nargs="*")
    o.add_argument("--all", action="store_true", help="cuenta como pendiente lo que no tenga extracción de esta versión")
    r = sub.add_parser("run", help="ejecuta las órdenes pendientes → extractions")
    r.add_argument("--tag", nargs="*")
    r.add_argument("--all", action="store_true", help="reextrae lo que no tenga extracción con esta versión")
    r.add_argument("--limit", type=int)
    r.add_argument("--dry-run", action="store_true", help="extrae y valida, pero no escribe nada")
    s = sub.add_parser("status", help="extracciones por estado y vigentes por equipo")
    s.add_argument("--tag", nargs="*")
    w = sub.add_parser("show", help="lecturas de la extracción vigente de un equipo")
    w.add_argument("--tag", required=True)
    w.add_argument("--rev", type=int)
    w.add_argument("--json", action="store_true")
    v = sub.add_parser("evaluate", help="frente a la verdad leída a mano (VELLUM_DATOS/verdad)")
    v.add_argument("--truth")
    v.add_argument("--out")
    return ap


COMMANDS = {"ordenes": cmd_ordenes, "run": cmd_run, "status": cmd_status, "show": cmd_show, "evaluate": cmd_evaluate}


def main(argv: list[str] | None = None, db: Almacen | None = None) -> int:
    """``db``: un almacén ya abierto (tests); si no, el de --almacen o VELLUM_ALMACEN."""
    args = build_parser().parse_args(argv)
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

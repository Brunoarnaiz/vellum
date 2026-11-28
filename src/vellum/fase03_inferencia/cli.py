"""Línea de comandos de la fase 03 (``python -m vellum inferencia …``): JSON crudo → JSON definitivo (capa B).

    run        [--tag TAG ...] [--extraction ID] [--reprocess] [--juez [--juez-modelo opus|sonnet|haiku]]
               [--proyecto P] [--dry-run]           resuelve las extracciones vigentes → validated_extractions
    status     [--tag TAG ...]                     JSON definitivos por estado y triaje
    show       --tag TAG [--rev N] [--json]        resumen (o el JSON entero) del definitivo vigente
    preguntas  [--tag TAG ...]                     preguntas abiertas para ingeniería y para el cliente

Opción común: ``--almacen supabase | local | local:<carpeta>`` (por defecto VELLUM_ALMACEN o supabase).

Por defecto ``run`` resuelve las extracciones vigentes que aún no tienen JSON definitivo; ``--reprocess`` las
vuelve a resolver todas (cuando cambia el resolutor). Sin IA por defecto: el juez solo entra con ``--juez`` (Opus;
``VELLUM_LLM_OPUS=haiku`` para probar con Haiku), por ``vellum.core.ia``. ``--proyecto`` activa las reglas de
proyecto APPROVED de inference_rules.

Viene de hack-tc03: ``databricks/notebooks/31_fase03_validacion.py`` y el subcomando ``resolve`` de
``ga2model/cli.py``, sin Spark.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter

from vellum.core.almacen import Almacen, AlmacenError, conectar

from . import tablas as T


def cmd_run(db: Almacen, args) -> int:
    if args.extraction:
        todo = [r for r in T.latest_extractions(db) if r["extraction_id"] in args.extraction]
        faltan = set(args.extraction) - {r["extraction_id"] for r in todo}
        for x in sorted(faltan):
            print(f"   · {x}: no es una extracción vigente", file=sys.stderr)
    else:
        todo = T.pendientes(db, tags=args.tag or None, reprocess=args.reprocess)
    if not todo:
        print("Nada que resolver (todas las extracciones vigentes tienen su JSON definitivo; --reprocess para repetir).")
        return 0
    judge = None
    if args.juez:
        from vellum.core import ia
        from .juez import Judge
        err = ia.error_credenciales()
        if err:
            print(f"ERROR: el juez no puede llamar al modelo: {err}", file=sys.stderr)
            return 2
        judge = Judge(model_key=args.juez_modelo)
        print(f"Juez: {judge.model_id} por {judge.provider} (caché en {judge.cache_dir})")
    print(f"{len(todo)} extracciones por resolver en {db.descripcion}"
          f"{' (simulación: no se escribe nada)' if args.dry_run else ''}")
    fallos = []
    for ex in todo:
        t0 = time.time()
        try:
            res, v, _f = T.run_extraction(db, ex["extraction_id"], judge=judge, write=not args.dry_run,
                                          project_id=args.proyecto)
            sev = Counter(i["severity"] for i in res.model["issues"])
            usados = getattr(getattr(res, "silver", None), "used", {}) or {}
            print(f"   {ex['tag']:10} rev{ex['rev']} → {'OK' if not res.errors else 'NO CUMPLE':9} "
                  f"{res.review_status:13} {len(res.questions)} preguntas · {v['n_fields']} campos "
                  f"({v['n_fields_rules']} reglas, {v['n_fields_judge']} juez) · {sev['BLOCKER']} bloqueos, "
                  f"{sev['MAJOR']} graves · fase 01: {sum(usados.values())} · {time.time() - t0:.1f} s"
                  + (f"\n      {'; '.join(res.errors[:2])}" if res.errors else ""))
            if res.errors:
                fallos.append(ex)
        except Exception as e:  # noqa: BLE001 — una extracción que falla no para las demás
            fallos.append(ex)
            print(f"   {ex['tag']:10} rev{ex['rev']} → FALLA     {type(e).__name__}: {str(e)[:300]}")
    if judge is not None:
        print(f"Juez: {judge.model_id}" + (f" · ÚLTIMO ERROR: {judge.last_error}" if judge.last_error else " · sin errores"))
    print(f"{len(todo)} extracciones: {len(todo) - len(fallos)} bien, {len(fallos)} con fallo")
    return 0 if not fallos else 1


def _vigentes(db: Almacen, tags: list[str] | None) -> list[dict]:
    cols = ["validated_extraction_id", "extraction_id", "tag", "rev", "status", "review_status", "n_open_questions",
            "n_fields", "n_fields_rules", "n_fields_judge", "n_required_missing", "overall_confidence", "model",
            "created_at"]
    rows = [r for r in db.leer("validated_extractions", cols, **({"en": {"tag": tags}} if tags else {}))
            if r.get("status") != "SUPERSEDED"]
    best: dict[tuple, dict] = {}
    for r in rows:
        k = (r["tag"], int(r["rev"] or 0))
        if k not in best or T._ts(r["created_at"]) > T._ts(best[k]["created_at"]):
            best[k] = r
    return sorted(best.values(), key=lambda r: (r["tag"], int(r["rev"] or 0)))


def cmd_status(db: Almacen, args) -> int:
    print(f"Almacén {db.descripcion}")
    todas = db.leer("validated_extractions", ["status", "review_status", "tag"],
                    **({"en": {"tag": args.tag}} if args.tag else {}))
    print(f"   validated_extractions {len(todas):>5}")
    for (st, n) in sorted(Counter(r["status"] for r in todas).items(), key=lambda x: str(x[0])):
        print(f"      {st or '-':12} {n}")
    for r in _vigentes(db, args.tag or None):
        print(f"   {r['tag']:10} rev{r['rev']} {r['status']:10} {r['review_status'] or '-':13} "
              f"{r['n_open_questions'] or 0} preguntas · {r['n_fields']} campos ({r['n_fields_rules']} reglas, "
              f"{r['n_fields_judge']} juez) · faltan {r['n_required_missing']} · conf {r['overall_confidence']:.2f}"
              + (f" · juez {r['model']}" if r.get("model") else ""))
    pend = T.pendientes(db, tags=args.tag or None)
    if pend:
        print(f"   {len(pend)} extracciones sin JSON definitivo: python -m vellum inferencia run")
    return 0


def cmd_show(db: Almacen, args) -> int:
    cands = [r for r in _vigentes(db, [args.tag]) if args.rev is None or int(r["rev"]) == args.rev]
    if not cands:
        print(f"No hay JSON definitivo de {args.tag}" + (f" rev{args.rev}" if args.rev is not None else ""),
              file=sys.stderr)
        return 1
    r = max(cands, key=lambda r: int(r["rev"]))
    m = db.leer("validated_extractions", ["payload"],
                igual={"validated_extraction_id": r["validated_extraction_id"]})[0]["payload"]
    if args.json:
        print(json.dumps(m, ensure_ascii=False, indent=1, default=str))
        return 0
    eq = m["equipment"]
    print(f"{eq['tag']} rev{eq['rev']} · {eq['class']} · {r['validated_extraction_id']} · {r['review_status']}")
    for c in m["components"]:
        ps = " ".join(f"{k}={p['v']}{'*' if p.get('b') not in ('READ', 'RECONCILED') else ''}"
                      for k, p in list(c["params"].items())[:8] if isinstance(p, dict) and "v" in p)
        print(f"   {c['id']:22} {c.get('kind') or '':16} {ps}")
    for i in m["issues"]:
        if i["severity"] in ("BLOCKER", "MAJOR"):
            print(f"   ⚠ {i['severity']:7} {i['code']:18} {i['message'][:140]}")
    print("   (* = no leído tal cual: deducido, de norma, inferido o por defecto)")
    return 0


def cmd_preguntas(db: Almacen, args) -> int:
    vig = {r["validated_extraction_id"]: r for r in _vigentes(db, args.tag or None)}
    qs = db.leer("review_questions", ["question_id", "validated_extraction_id", "tag", "rev", "audience", "kind",
                                      "question_text", "options", "current_option_id", "priority", "asked_by"],
                 igual={"status": "OPEN"}, en={"validated_extraction_id": list(vig)})
    if not qs:
        print("Sin preguntas abiertas.")
        return 0
    for q in sorted(qs, key=lambda q: (q["tag"], q["rev"], -(q["priority"] or 0))):
        opts = ", ".join(f"{o['option_id']}={o.get('label')}" for o in (q["options"] or [])[:4])
        print(f"   {q['tag']:10} rev{q['rev']} {q['audience']:8} {q['kind']:15} {q['question_text']}\n"
              f"      opciones: {opts} (ahora: {q['current_option_id']}) · {q['asked_by']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m vellum inferencia",
                                 description="Fase 03: JSON crudo → JSON definitivo (capa B) y preguntas mínimas")
    ap.add_argument("--almacen", help="supabase · local · local:<carpeta> (por defecto VELLUM_ALMACEN o supabase)")
    sub = ap.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="resuelve las extracciones vigentes → validated_extractions")
    r.add_argument("--tag", nargs="*")
    r.add_argument("--extraction", nargs="*", help="solo estas extracciones (extraction_id)")
    r.add_argument("--reprocess", action="store_true", help="vuelve a resolver también las que ya tienen definitivo")
    r.add_argument("--juez", action="store_true", help="segunda opinión de Claude en los casos dudosos")
    r.add_argument("--juez-modelo", choices=["opus", "sonnet", "haiku"], help="por defecto VELLUM_JUEZ_MODELO u opus")
    r.add_argument("--proyecto", help="activa las reglas de proyecto APPROVED de inference_rules")
    r.add_argument("--dry-run", action="store_true", help="resuelve y valida, pero no escribe nada")
    s = sub.add_parser("status", help="JSON definitivos por estado y triaje")
    s.add_argument("--tag", nargs="*")
    w = sub.add_parser("show", help="resumen del JSON definitivo vigente de un equipo")
    w.add_argument("--tag", required=True)
    w.add_argument("--rev", type=int)
    w.add_argument("--json", action="store_true")
    q = sub.add_parser("preguntas", help="preguntas abiertas")
    q.add_argument("--tag", nargs="*")
    return ap


COMMANDS = {"run": cmd_run, "status": cmd_status, "show": cmd_show, "preguntas": cmd_preguntas}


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

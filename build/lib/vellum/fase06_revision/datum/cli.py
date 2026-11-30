"""Línea de comandos de Datum (``python -m vellum datum …``).

    publicar [--ver]                          lleva el catálogo del código a datum_tools (--ver: solo enseña)
    catalogo                                  herramientas y guías activas de datum_tools
    preguntar "…" [--tag T] [--rev N]         un turno en la terminal; con --email se guarda la conversación
              [--modelo haiku|sonnet|opus] [--email E] [--sesion ID] [--permitir PLAN]
    servir [--host H] [--puerto P]            la API HTTP de la web (fase06_revision/api) con uvicorn

Opción común: ``--almacen supabase | local | local:<carpeta>`` (por defecto VELLUM_ALMACEN o supabase).
``preguntar`` llama al modelo (ANTHROPIC_API_KEY o VERCEL_AI_GATEWAY); por defecto Haiku (VELLUM_DATUM_MODELO).

Viene de ``python -m chat`` (turno por consola y ``publicar``) de hack-tc03.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any

from vellum.core.almacen import Almacen, AlmacenError, conectar

from .catalogo import TABLA, filas_codigo, leer, publicar
from .modelo import familia_por_defecto
from .sesiones import usuario_por_correo
from .turno import turno


def _publicar(db: Almacen, a: argparse.Namespace) -> int:
    cambios = publicar(db, filas_codigo(), escribir=not a.ver)
    for clave, nombres in cambios.items():
        print(f"{clave:10} {', '.join(nombres) or '—'}")
    if not a.ver:
        print(f"{TABLA} al día")
    return 0


def _catalogo(db: Almacen, _a: argparse.Namespace) -> int:
    cat = leer(db)
    for f in cat.herramientas:
        print(f"tool   {f.name:30} {'' if f.read_only else 'escribe  '}{f.skill or ''}")
    for g in cat.guias.values():
        print(f"skill  {g.name:30} {' '.join(g.triggers)}")
    return 0


def _preguntar(db: Almacen, a: argparse.Namespace) -> int:
    user_id = usuario_por_correo(db, a.email) if a.email else None
    pantalla = {"tag": a.tag, "rev": a.rev} if a.tag else None

    async def emit(ev: dict[str, Any]) -> None:
        t = ev["type"]
        if t == "text":
            print(ev["delta"], end="", flush=True)
        elif t == "tool":
            print(f"\n⏺ {ev['name']}({json.dumps(ev['args'], ensure_ascii=False)})", file=sys.stderr)
        elif t == "tool_result":
            print(f"  ⎿ {ev['summary']} ({ev['ms']} ms)", file=sys.stderr)
        elif t == "skill":
            print(f"\n✦ guía {ev['name']} ({ev['reason']})", file=sys.stderr)
        elif t == "session":
            print(f"conversación {ev['id']}", file=sys.stderr)
        elif t == "permiso":
            print(f"\n▣ plan {ev['plan_id']} ({len(ev['cambios'])} cambios): para guardarlo, repite con "
                  f"--sesion … --permitir {ev['plan_id']}", file=sys.stderr)

    print(f"modelo: {a.modelo or familia_por_defecto()}", file=sys.stderr)
    r = asyncio.run(turno(db, mensaje=a.mensaje, usuario=a.email or db.usuario, emit=emit, user_id=user_id,
                          sesion=a.sesion, pantalla=pantalla, familia=a.modelo, permitir=a.permitir))
    print(f"\n\n[{r['stop']} · {r['steps']} vueltas · {r['tokens_in']} tokens de entrada · {r['tokens_out']} de salida"
          f" · {r['cost_usd']:.4f} USD]", file=sys.stderr)
    return 0


def _servir(a: argparse.Namespace) -> int:
    import uvicorn

    from vellum.core.almacen import cargar_env
    from vellum.fase06_revision.api.app import crear_app

    cargar_env()
    uvicorn.run(crear_app(), host=a.host, port=a.puerto, log_level="info")
    return 0


COMMANDS = {"publicar": _publicar, "catalogo": _catalogo, "preguntar": _preguntar}


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="vellum datum", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--almacen", help="supabase · local · local:<carpeta> (por defecto VELLUM_ALMACEN o supabase)")
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("publicar", help="lleva el catálogo del código a datum_tools")
    s.add_argument("--ver", action="store_true", help="enseña qué cambiaría sin escribir")
    sub.add_parser("catalogo", help="herramientas y guías activas")
    s = sub.add_parser("preguntar", help="un turno de Datum en la terminal")
    s.add_argument("mensaje")
    s.add_argument("--tag", help="equipo abierto en pantalla (activa la guía de ficha de equipo)")
    s.add_argument("--rev", type=int, help="revisión abierta en pantalla")
    s.add_argument("--modelo", choices=["haiku", "sonnet", "opus"], help="familia (por defecto VELLUM_DATUM_MODELO)")
    s.add_argument("--email", help="usuario de app_users: guarda la conversación en datum_sessions")
    s.add_argument("--sesion", help="continúa esta conversación (necesita --email)")
    s.add_argument("--permitir", metavar="PLAN", help="pulsa «Aplicar» en ese plan de la conversación")
    s = sub.add_parser("servir", help="la API HTTP de Datum para la web")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--puerto", type=int, default=8000)
    return ap


def main(argv: list[str] | None = None, db: Almacen | None = None) -> int:
    """``db``: un almacén ya abierto (tests); si no, el de --almacen o VELLUM_ALMACEN."""
    args = build_parser().parse_args(argv)
    if args.command == "servir":
        return _servir(args)
    own = db is None
    try:
        db = db or conectar(args.almacen)
        return COMMANDS[args.command](db, args)
    except (AlmacenError, PermissionError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    finally:
        if own and db is not None:
            db.cerrar()

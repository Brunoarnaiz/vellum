"""Línea de comandos del worker (``python -m vellum worker …``).

    run          [--una-vez] [--etapas E …] [--ocr tesseract|auto|azure|none] [--intervalo S] [--nombre N]
                                          el worker en marcha: planifica, ejecuta y espera avisos (o una pasada)
    planificar   [--etapas E …]           encola lo pendiente y lo cuenta, sin ejecutar nada
    estado       [--fallidos N]           órdenes por etapa y estado, y las últimas que fallaron
    reintentar   [--job ID …] [--etapa E] [--tambien-hechas]
                                          vuelve a poner en PENDING las DEAD_LETTER (o también las hechas y canceladas)

Opción común: ``--almacen supabase | local | local:<carpeta>`` (por defecto VELLUM_ALMACEN o supabase). Con Supabase
la cola es ``ops.jobs`` (migración ``20261129200000_ops``, por DATABASE_URL); con el almacén local va en memoria y
``run`` hace una sola pasada.

Variables: VELLUM_WORKER_ETAPAS (lista separada por comas), VELLUM_WORKER_OCR, VELLUM_WORKER_INTERVALO,
VELLUM_WORKER_NOMBRE y VELLUM_WORKER_PROCESOS (procesos del preprocesado). El worker nunca llama a modelos de pago.
"""
from __future__ import annotations

import argparse
import os
import sys

from vellum.core.almacen import Almacen, AlmacenError, conectar

from .bucle import Worker, nombre_por_defecto
from .cola import ETAPAS, ColaMemoria, ColaPostgres
from .etapas import Config


def _etapas(valor: list[str] | None) -> list[str]:
    lista = valor or [e for e in (os.environ.get("VELLUM_WORKER_ETAPAS") or "").replace(",", " ").split() if e]
    lista = [e.strip().upper() for e in lista] or list(ETAPAS)
    malas = [e for e in lista if e not in ETAPAS]
    if malas:
        raise SystemExit(f"Etapas desconocidas: {', '.join(malas)} (valen {', '.join(ETAPAS)})")
    return lista


def abrir_cola(db: Almacen, nombre: str, *, lease_s: float = 900, max_intentos: int = 3):
    """``ops.jobs`` si el almacén es Postgres (DATABASE_URL); si no, una cola en memoria."""
    url = getattr(db, "_database_url", None)
    if url:
        return ColaPostgres(url, nombre, lease_s=lease_s, max_intentos=max_intentos)
    return ColaMemoria(nombre, lease_s=lease_s, max_intentos=max_intentos)


def _comprobar_ocr(ocr: str) -> str | None:
    if ocr == "none":
        return None
    from vellum.fase01_ingesta.preprocesado.ocr import make_engine
    try:
        return None if make_engine(ocr) is not None else "no hay motor de OCR"
    except Exception as e:  # noqa: BLE001
        return str(e)


def cmd_run(db: Almacen, a) -> int:
    from vellum.fase04_motor_ifc.compilacion import engine_version

    import multiprocessing

    # El preprocesado abre procesos (ProcessPoolExecutor) mientras el latido corre en otro hilo: con fork() el hijo
    # podría heredar un candado tomado. forkserver crea los hijos desde un proceso limpio, sin hilos.
    if "forkserver" in multiprocessing.get_all_start_methods():
        multiprocessing.set_start_method("forkserver", force=True)
    etapas = _etapas(a.etapas)
    if "PREPROCESS" in etapas:
        err = _comprobar_ocr(a.ocr)
        if err:
            print(f"ERROR: {err}. Instala Tesseract (apt install tesseract-ocr tesseract-ocr-spa), configura Azure DI o "
                  "arranca con --ocr none (las páginas escaneadas se quedarían sin texto)", file=sys.stderr)
            return 2
    cola = abrir_cola(db, a.nombre, lease_s=a.lease, max_intentos=a.max_intentos)
    try:
        cola.comprobar()
        cfg = Config(ocr=a.ocr, procesos=a.procesos, recortes=not a.sin_recortes, ifc_schema=a.schema,
                     engine_version=engine_version())
        w = Worker(db, cola, cfg, etapas=etapas)
        cuenta = w.bucle(una_vez=a.una_vez or not cola.persistente, intervalo_s=a.intervalo)
        print("Órdenes: " + (" · ".join(f"{k}={v}" for k, v in cuenta.items()) or "ninguna"))
        return 1 if any(k.endswith("FALLO") for k in cuenta) and (a.una_vez or not cola.persistente) else 0
    finally:
        cola.cerrar()


def cmd_planificar(db: Almacen, a) -> int:
    from vellum.fase04_motor_ifc.compilacion import engine_version

    cola = abrir_cola(db, a.nombre)
    try:
        cola.comprobar()
        w = Worker(db, cola, Config(engine_version=engine_version()), etapas=_etapas(a.etapas))
        print(f"{w.planificar()} órdenes nuevas en la cola")
        return _estado(cola, 10)
    finally:
        cola.cerrar()


def _estado(cola, fallidos: int) -> int:
    filas = cola.estado()
    if not filas:
        print("La cola está vacía.")
        return 0
    por_etapa: dict[str, dict[str, int]] = {}
    for f in filas:
        por_etapa.setdefault(f["stage"], {})[f["status"]] = f["n"]
    estados = ["PENDING", "RUNNING", "RETRY_WAIT", "SUCCEEDED", "CANCELLED", "DEAD_LETTER"]
    print(f"{'etapa':11}" + "".join(f"{s:>12}" for s in estados))
    for e in ETAPAS:
        if e in por_etapa:
            print(f"{e:11}" + "".join(f"{por_etapa[e].get(s, 0):>12}" for s in estados))
    malas = cola.fallidos(fallidos) if fallidos else []
    if malas:
        print("\nÚltimas que fallaron:")
        for m in malas:
            det = (m.get("last_error_detail") or "").strip().splitlines()
            print(f"   {m['status']:11} {m['stage']:10} {m['subject'][:40]:40} {m.get('last_error_type') or '-'} · "
                  f"{det[0][:120] if det else ''}\n      job_id {m['job_id']}")
    return 0


def cmd_estado(db: Almacen, a) -> int:
    cola = abrir_cola(db, a.nombre)
    try:
        cola.comprobar()
        if not cola.persistente:
            print("Con el almacén local la cola vive en memoria mientras corre el worker: no hay estado que ver.")
            return 0
        return _estado(cola, a.fallidos)
    finally:
        cola.cerrar()


def cmd_reintentar(db: Almacen, a) -> int:
    cola = abrir_cola(db, a.nombre)
    try:
        cola.comprobar()
        estados = ("DEAD_LETTER", "SUCCEEDED", "CANCELLED") if a.tambien_hechas else ("DEAD_LETTER",)
        n = cola.reintentar(job_ids=a.job or None, etapa=a.etapa.upper() if a.etapa else None, estados=estados)
        print(f"{n} órdenes otra vez en PENDING")
        return 0
    finally:
        cola.cerrar()


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m vellum worker", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--almacen", help="supabase · local · local:<carpeta> (por defecto VELLUM_ALMACEN o supabase)")
    ap.add_argument("--nombre", default=os.environ.get("VELLUM_WORKER_NOMBRE") or nombre_por_defecto(),
                    help="quién reserva las órdenes (por defecto, máquina-pid)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="el worker en marcha (o una pasada con --una-vez)")
    r.add_argument("--una-vez", action="store_true", help="una pasada (todas las etapas hasta que no quede nada) y sale")
    r.add_argument("--etapas", nargs="*", metavar="ETAPA", help=f"solo estas: {' '.join(ETAPAS)}")
    r.add_argument("--ocr", default=os.environ.get("VELLUM_WORKER_OCR") or "tesseract",
                   choices=["tesseract", "auto", "azure", "none"], help="motor de OCR del preprocesado")
    r.add_argument("--procesos", type=int, default=int(os.environ.get("VELLUM_WORKER_PROCESOS") or 2),
                   help="procesos del preprocesado")
    r.add_argument("--sin-recortes", action="store_true", help="sin recortes a 300 ppp (más rápido)")
    r.add_argument("--schema", default="IFC4", choices=["IFC4", "IFC4X3"])
    r.add_argument("--intervalo", type=float, default=float(os.environ.get("VELLUM_WORKER_INTERVALO") or 30),
                   help="segundos entre planificaciones sin avisos")
    r.add_argument("--lease", type=float, default=900, help="segundos de reserva (se renueva cada minuto)")
    r.add_argument("--max-intentos", type=int, default=3)
    p = sub.add_parser("planificar", help="encola lo pendiente sin ejecutarlo")
    p.add_argument("--etapas", nargs="*", metavar="ETAPA")
    s = sub.add_parser("estado", help="órdenes por etapa y estado, y las que fallaron")
    s.add_argument("--fallidos", type=int, default=10, help="cuántas de las que fallaron enseñar")
    t = sub.add_parser("reintentar", help="DEAD_LETTER → PENDING")
    t.add_argument("--job", nargs="*", help="job_id concretos")
    t.add_argument("--etapa", choices=[e.lower() for e in ETAPAS] + list(ETAPAS))
    t.add_argument("--tambien-hechas", action="store_true", help="también las SUCCEEDED y CANCELLED")
    return ap


COMANDOS = {"run": cmd_run, "planificar": cmd_planificar, "estado": cmd_estado, "reintentar": cmd_reintentar}


def main(argv: list[str] | None = None, db: Almacen | None = None) -> int:
    a = build_parser().parse_args(argv)
    propio = db is None
    try:
        db = db or conectar(a.almacen)
        return COMANDOS[a.cmd](db, a)
    except (AlmacenError, RuntimeError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    finally:
        if propio and db is not None:
            db.cerrar()

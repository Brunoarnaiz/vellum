"""El bucle del worker: planificar → reservar → ejecutar → terminar, hasta que no quede nada; después, esperar un aviso
(``NOTIFY vellum_worker``) o el intervalo.

Una **pasada** planifica todas las etapas, vacía la cola (por orden de etapa) y vuelve a planificar mientras haya
salido trabajo: así un PDF recién subido recorre preprocesado → clasificación → extracción → inferencia → IFC en la
misma pasada. Cada orden corre con un **latido** que renueva su reserva y con la salida de la fase recogida (la cola
de esa salida va al resultado o al error de la orden). Un fallo de una orden no para al worker; un fallo de red con la
cola se reintenta en la siguiente vuelta.

Con SIGTERM o SIGINT termina la orden en curso y sale (lo que hace un orquestador de contenedores al parar).
"""
from __future__ import annotations

import contextlib
import io
import os
import signal
import socket
import sys
import threading
import time
import traceback
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Callable

from vellum.core.almacen import Almacen

from .cola import ETAPAS, ColaMemoria, ColaPostgres, Trabajo
from .etapas import ETAPAS_POR_DEFECTO, Config, Etapa, Salida

COLA_SALIDA = 4000           # caracteres de la salida de la fase que se guardan con la orden
MAX_RONDAS = 50              # planificaciones por pasada: corta un bucle si una etapa no deja de dar órdenes


def nombre_por_defecto() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


def _hora() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%S")


class _Copia(io.TextIOBase):
    """Escribe en la salida de verdad y guarda una copia (la salida de la fase durante una orden)."""

    def __init__(self, destino):
        self.destino, self.buf = destino, io.StringIO()

    def write(self, s: str) -> int:
        self.buf.write(s)
        return self.destino.write(s)

    def flush(self) -> None:
        self.destino.flush()

    def cola(self) -> str:
        return self.buf.getvalue()[-COLA_SALIDA:]


def tipo_de_error(e: BaseException) -> str:
    """TRANSIENT si es de red o de la base de datos (tiene sentido reintentar); si no, ERROR."""
    transitorios: tuple[type, ...] = (ConnectionError, TimeoutError)
    try:
        import psycopg
        transitorios += (psycopg.OperationalError,)
    except ImportError:
        pass
    try:
        import requests
        transitorios += (requests.ConnectionError, requests.Timeout)
    except ImportError:
        pass
    return "TRANSIENT" if isinstance(e, transitorios) else "ERROR"


class Worker:
    def __init__(self, db: Almacen, cola: ColaPostgres | ColaMemoria, cfg: Config | None = None, *,
                 etapas: list[str] | tuple[str, ...] | None = None, definiciones: dict[str, Etapa] | None = None,
                 latido_s: float = 60, log: Callable[[str], None] | None = None):
        self.db, self.cola, self.cfg = db, cola, cfg or Config()
        defs = definiciones or ETAPAS_POR_DEFECTO
        self.etapas = [e for e in ETAPAS if e in defs and (not etapas or e in etapas)]
        self.defs = defs
        self.latido_s = latido_s
        self._log = log or (lambda m: print(f"[{_hora()}] {m}", flush=True))
        self.parar = False
        self.cuenta: Counter = Counter()

    def log(self, m: str) -> None:
        self._log(m)

    # ------------------------------------------------------------ planificar

    def planificar(self) -> int:
        """Encola lo pendiente de cada etapa. Una etapa que falla al planificar no impide planificar las demás."""
        nuevas = 0
        for e in self.etapas:
            try:
                trabajos = self.defs[e].planificar(self.db, self.cfg)
            except Exception as exc:  # noqa: BLE001
                self.log(f"✗ planificar {e}: {type(exc).__name__}: {exc}")
                if tipo_de_error(exc) == "TRANSIENT":
                    self.db.cerrar()
                continue
            n = self.cola.encolar(trabajos)
            if n:
                self.log(f"+ {e}: {n} órdenes nuevas ({len(trabajos)} pendientes)")
            nuevas += n
        return nuevas

    # ------------------------------------------------------------ ejecutar

    def _latir(self, t: Trabajo, fin: threading.Event) -> None:
        while not fin.wait(self.latido_s):
            try:
                if not self.cola.renovar(t):
                    self.log(f"⚠ {t.etapa} {t.sujeto}: la reserva ya no es de este worker")
                    return
            except Exception as exc:  # noqa: BLE001 — el siguiente latido lo vuelve a intentar
                self.log(f"⚠ latido {t.job_id}: {type(exc).__name__}: {exc}")

    def ejecutar(self, t: Trabajo) -> Salida:
        """Ejecuta una orden ya reservada y la cierra en la cola. Devuelve cómo acabó."""
        self.log(f"▶ {t.etapa} {t.sujeto} (intento {t.intentos}/{t.max_intentos})")
        fin = threading.Event()
        latido = threading.Thread(target=self._latir, args=(t, fin), daemon=True)
        latido.start()
        copia = _Copia(sys.stdout)
        try:
            with contextlib.redirect_stdout(copia):
                salida = self.defs[t.etapa].ejecutar(self.db, t, self.cfg)
        except Exception as exc:  # noqa: BLE001 — una orden que falla no para al worker
            tipo = tipo_de_error(exc)
            salida = Salida.fallo(tipo, f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=6)}")
            if tipo == "TRANSIENT":
                self.db.cerrar()             # la conexión puede haberse quedado rota: se reabre en la siguiente
        finally:
            fin.set()
            latido.join(timeout=5)
        salida.resultado.setdefault("salida", copia.cola())
        if salida.estado == "HECHO":
            ok = self.cola.terminar(t, salida.resultado)
            self.log(f"✓ {t.etapa} {t.sujeto}" + ("" if ok else " (la reserva ya no era de este worker)"))
        elif salida.estado == "OBSOLETO":
            self.cola.cancelar(t, salida.resultado.get("motivo", ""))
            self.log(f"· {t.etapa} {t.sujeto}: {salida.resultado.get('motivo')}")
        else:
            detalle = (salida.detalle or "") + ("\n--- salida ---\n" + copia.cola() if copia.cola() else "")
            nuevo = self.cola.fallar(t, salida.tipo or "ERROR", detalle, reintentable=salida.reintentable)
            self.log(f"✗ {t.etapa} {t.sujeto}: {salida.tipo} → {nuevo}: {(salida.detalle or '')[:200]}")
        self.cuenta[(t.etapa, salida.estado)] += 1
        return salida

    def ejecutar_siguiente(self) -> bool:
        t = self.cola.reservar(tuple(self.etapas))
        if t is None:
            return False
        self.ejecutar(t)
        return True

    # ------------------------------------------------------------ bucle

    def pasada(self) -> int:
        """Planifica y vacía la cola hasta que no salga más trabajo. Devuelve las órdenes ejecutadas."""
        total = 0
        for _ in range(MAX_RONDAS):
            self.planificar()
            n = 0
            while not self.parar and self.ejecutar_siguiente():
                n += 1
            total += n
            if n == 0 or self.parar:
                break
        else:
            self.log(f"⚠ {MAX_RONDAS} rondas seguidas con trabajo: se espera a la siguiente pasada")
        return total

    def _senales(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            return

        def parar(signum, _frame):
            self.log(f"Señal {signal.Signals(signum).name}: termino la orden en curso y salgo")
            self.parar = True

        signal.signal(signal.SIGTERM, parar)
        signal.signal(signal.SIGINT, parar)

    def bucle(self, *, una_vez: bool = False, intervalo_s: float = 30) -> dict[str, Any]:
        """El worker en marcha. ``una_vez``: una pasada y sale (cron, pruebas, almacén local)."""
        self._senales()
        escucha = self.cola.persistente and not una_vez and self.cola.escuchar()
        self.log(f"Worker {getattr(self.cola, 'nombre', '')} · etapas {', '.join(self.etapas)} · motor IFC "
                 f"{self.cfg.engine_version or '-'} · OCR {self.cfg.ocr}"
                 + ("" if una_vez else f" · {'escucha avisos y ' if escucha else ''}planifica cada {intervalo_s:g} s"))
        while not self.parar:
            try:
                hechas = self.pasada()
            except Exception as exc:  # noqa: BLE001 — la cola o el almacén sin red: se vuelve a intentar
                self.log(f"✗ pasada: {type(exc).__name__}: {exc}")
                if una_vez:
                    raise
                self.cola.cerrar()
                self.db.cerrar()
                hechas = 0
            if una_vez:
                break
            if hechas:
                continue
            self._esperar(intervalo_s)
        return {f"{e} {s}": n for (e, s), n in sorted(self.cuenta.items())}

    def _esperar(self, segundos: float) -> None:
        """Espera un aviso o ``segundos``, en tramos de un segundo: una señal (SIGTERM) no interrumpe la espera de
        psycopg, así que entre tramo y tramo se mira si hay que parar."""
        fin = time.monotonic() + segundos
        while not self.parar:
            resto = fin - time.monotonic()
            if resto <= 0 or self.cola.esperar(min(1.0, resto)):
                return

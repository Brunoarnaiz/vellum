"""La cola del worker: ``ops.jobs`` en Postgres (``ColaPostgres``) o en memoria (``ColaMemoria``, para el almacén local
y los tests). Las dos se comportan igual:

* ``encolar``: inserta las órdenes nuevas; una que ya existe (con cualquier estado) no se toca. Por eso una orden en
  DEAD_LETTER no vuelve sola: hace falta ``reintentar``.
* ``reservar``: la siguiente orden lista (PENDING, RETRY_WAIT vencida o RUNNING con la reserva caducada), por etapa,
  prioridad, revisión y antigüedad, y nunca dos con la misma ``lock_key`` a la vez. Cuenta un intento.
* ``terminar``, ``fallar`` y ``cancelar``: solo el worker que la reservó. ``fallar`` reintenta con espera creciente
  (``espera_base_s × 4^(intento − 1)``) hasta ``max_attempts`` y después la deja en DEAD_LETTER; un fallo no
  reintentable va directo a DEAD_LETTER.
* ``renovar``: alarga la reserva mientras se trabaja (el latido del worker).

Viene de hack-tc03: ``ga2model/ifc_jobs.py`` (encolar, reservar, terminar y fallar con huella anti-duplicados) y la
cola de extracción de la migración 0101, sobre una sola tabla.
"""
from __future__ import annotations

import json
import threading
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

ETAPAS = ("PREPROCESS", "CLASSIFY", "EXTRACT", "INFER", "IFC")
ORDEN_ETAPA = {e: i + 1 for i, e in enumerate(ETAPAS)}
ACTIVOS = ("PENDING", "RETRY_WAIT", "RUNNING")
NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://vellum/ops/jobs")
CLAVE_RESERVA = 727_101_001          # pg_advisory_xact_lock: las reservas van de una en una (milisegundos)


def job_id_de(etapa: str, huella: str) -> str:
    return str(uuid.uuid5(NAMESPACE, f"{etapa}|{huella}"))


@dataclass
class Trabajo:
    """Una orden de ``ops.jobs``."""

    job_id: str
    etapa: str
    sujeto: str
    clave: str                                   # lock_key
    huella: str                                  # input_fingerprint
    tag: str | None = None
    rev: str | None = None
    equipment_id: str | None = None
    orden: int = 0                               # seq
    datos: dict[str, Any] = field(default_factory=dict)   # payload
    prioridad: int = 0
    # lo que pone la cola
    estado: str = "PENDING"
    intentos: int = 0
    max_intentos: int = 3
    siguiente: datetime | None = None
    reservado_por: str | None = None
    reserva_hasta: datetime | None = None
    error_tipo: str | None = None
    error: str | None = None
    resultado: dict[str, Any] | None = None
    creado: datetime | None = None

    @property
    def intento_id(self) -> str:
        return f"{self.job_id}:{self.intentos}"


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def espera(intento: int, base_s: float) -> float:
    """Segundos hasta el reintento ``intento + 1``: base, ×4, ×16…"""
    return base_s * 4 ** max(intento - 1, 0)


class ColaMemoria:
    """La cola en memoria, con las mismas reglas que la de Postgres. ``reloj`` permite fijar la hora en los tests."""

    persistente = False

    def __init__(self, nombre: str = "worker", *, lease_s: float = 900, max_intentos: int = 3,
                 espera_base_s: float = 30, reloj: Callable[[], datetime] = _ahora):
        self.nombre, self.lease_s, self.max_intentos, self.espera_base_s = nombre, lease_s, max_intentos, espera_base_s
        self.reloj = reloj
        self.trabajos: dict[str, Trabajo] = {}
        self.intentos: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def comprobar(self) -> None:
        pass

    def encolar(self, trabajos: list[Trabajo]) -> int:
        n = 0
        with self._lock:
            for t in trabajos:
                if t.job_id not in self.trabajos:
                    self.trabajos[t.job_id] = replace(t, estado="PENDING", intentos=0, max_intentos=self.max_intentos,
                                                      creado=self.reloj())
                    n += 1
        return n

    def _lista(self, t: Trabajo, ahora: datetime) -> bool:
        return (t.estado == "PENDING" or (t.estado == "RETRY_WAIT" and t.siguiente <= ahora)
                or (t.estado == "RUNNING" and t.reserva_hasta < ahora))

    def reservar(self, etapas: tuple[str, ...] | None = None) -> Trabajo | None:
        with self._lock:
            ahora = self.reloj()
            for t in self.trabajos.values():         # el worker murió las veces que se permitían
                if t.estado == "RUNNING" and t.reserva_hasta < ahora and t.intentos >= t.max_intentos:
                    self._perder(t)
                    t.estado, t.error_tipo, t.error = "DEAD_LETTER", "LEASE_EXPIRED", "la reserva caducó en cada intento"
                    t.reservado_por = t.reserva_hasta = None
            en_marcha = {t.clave for t in self.trabajos.values() if t.estado == "RUNNING" and t.reserva_hasta >= ahora}
            listos = [t for t in self.trabajos.values() if self._lista(t, ahora) and t.clave not in en_marcha
                      and (not etapas or t.etapa in etapas)]
            if not listos:
                return None
            t = min(listos, key=lambda x: (ORDEN_ETAPA[x.etapa], -x.prioridad, x.orden, x.creado))
            if t.estado == "RUNNING":
                self._perder(t)
            t.estado, t.reservado_por = "RUNNING", self.nombre
            t.reserva_hasta = ahora + timedelta(seconds=self.lease_s)
            t.intentos += 1
            self.intentos.append({"attempt_id": t.intento_id, "job_id": t.job_id, "attempt": t.intentos,
                                  "worker": self.nombre, "status": "RUNNING"})
            return replace(t)

    def _perder(self, t: Trabajo) -> None:
        for i in self.intentos:
            if i["job_id"] == t.job_id and i["status"] == "RUNNING":
                i["status"] = "LOST"

    def _mio(self, t: Trabajo) -> Trabajo | None:
        actual = self.trabajos.get(t.job_id)
        return actual if actual and actual.estado == "RUNNING" and actual.reservado_por == self.nombre else None

    def _cerrar_intento(self, t: Trabajo, estado: str, tipo: str | None = None, detalle: str | None = None) -> None:
        for i in self.intentos:
            if i["attempt_id"] == t.intento_id:
                i.update(status=estado, error_type=tipo, error_detail=detalle)

    def renovar(self, t: Trabajo) -> bool:
        with self._lock:
            actual = self._mio(t)
            if actual:
                actual.reserva_hasta = self.reloj() + timedelta(seconds=self.lease_s)
            return actual is not None

    def terminar(self, t: Trabajo, resultado: dict[str, Any] | None = None) -> bool:
        with self._lock:
            actual = self._mio(t)
            if actual:
                actual.estado, actual.resultado, actual.error_tipo, actual.error = "SUCCEEDED", resultado, None, None
                actual.reservado_por = actual.reserva_hasta = None
                self._cerrar_intento(actual, "SUCCEEDED")
            return actual is not None

    def cancelar(self, t: Trabajo, motivo: str) -> bool:
        with self._lock:
            actual = self._mio(t)
            if actual:
                actual.estado, actual.resultado = "CANCELLED", {"motivo": motivo}
                actual.reservado_por = actual.reserva_hasta = None
                self._cerrar_intento(actual, "CANCELLED")
            return actual is not None

    def fallar(self, t: Trabajo, tipo: str, detalle: str, *, reintentable: bool = True) -> str | None:
        with self._lock:
            actual = self._mio(t)
            if not actual:
                return None
            otra = reintentable and actual.intentos < actual.max_intentos
            actual.estado = "RETRY_WAIT" if otra else "DEAD_LETTER"
            actual.siguiente = self.reloj() + timedelta(seconds=espera(actual.intentos, self.espera_base_s)) if otra else None
            actual.error_tipo, actual.error = tipo, (detalle or "")[:8000]
            actual.reservado_por = actual.reserva_hasta = None
            self._cerrar_intento(actual, "FAILED", tipo, detalle)
            return actual.estado

    def estado(self) -> list[dict[str, Any]]:
        cuenta: dict[tuple[str, str], int] = {}
        for t in self.trabajos.values():
            cuenta[(t.etapa, t.estado)] = cuenta.get((t.etapa, t.estado), 0) + 1
        return [{"stage": e, "status": s, "n": n} for (e, s), n in sorted(cuenta.items(), key=lambda x: ORDEN_ETAPA[x[0][0]])]

    def fallidos(self, limite: int = 20) -> list[dict[str, Any]]:
        return [{"job_id": t.job_id, "stage": t.etapa, "subject": t.sujeto, "status": t.estado,
                 "attempt_count": t.intentos, "last_error_type": t.error_tipo, "last_error_detail": t.error}
                for t in self.trabajos.values() if t.estado in ("DEAD_LETTER", "RETRY_WAIT")][:limite]

    def reintentar(self, *, job_ids: list[str] | None = None, etapa: str | None = None,
                   estados: tuple[str, ...] = ("DEAD_LETTER",)) -> int:
        n = 0
        with self._lock:
            for t in self.trabajos.values():
                if t.estado in estados and (not job_ids or t.job_id in job_ids) and (not etapa or t.etapa == etapa):
                    t.estado, t.intentos, t.siguiente, t.error_tipo, t.error = "PENDING", 0, None, None, None
                    n += 1
        return n

    def escuchar(self) -> bool:
        return False

    def esperar(self, segundos: float) -> bool:
        import time
        time.sleep(segundos)
        return False

    def cerrar(self) -> None:
        pass


# ------------------------------------------------------------------------------------------------- Postgres

_COLS = ("job_id, stage, stage_order, subject, lock_key, tag, rev, equipment_id, seq, input_fingerprint, payload, "
         "status, priority, attempt_count, max_attempts, next_attempt_at, locked_by, lease_until, last_error_type, "
         "last_error_detail, result, created_at")

_INSERTAR = """
insert into ops.jobs (job_id, stage, stage_order, subject, lock_key, tag, rev, equipment_id, seq, input_fingerprint,
                      payload, priority, max_attempts)
select x.job_id, x.stage, x.stage_order, x.subject, x.lock_key, x.tag, x.rev, x.equipment_id, x.seq,
       x.input_fingerprint, x.payload, x.priority, %(max)s
from jsonb_to_recordset(%(filas)s::jsonb) as x(job_id text, stage text, stage_order smallint, subject text,
     lock_key text, tag text, rev text, equipment_id text, seq integer, input_fingerprint text, payload jsonb,
     priority integer)
on conflict (job_id) do nothing
returning job_id
"""

# Las órdenes RUNNING cuya reserva caducó en el último intento permitido: el worker murió cada vez
_AGOTADAS = """
with agotadas as (
  update ops.jobs set status = 'DEAD_LETTER', last_error_type = 'LEASE_EXPIRED',
         last_error_detail = 'la reserva caducó en cada intento (el worker murió o se quedó sin memoria)',
         locked_by = null, lease_until = null, finished_at = now(), updated_at = now()
  where status = 'RUNNING' and lease_until < now() and attempt_count >= max_attempts
  returning job_id
)
update ops.job_attempts a set status = 'LOST', finished_at = now()
from agotadas g where a.job_id = g.job_id and a.status = 'RUNNING'
"""

_RESERVAR = f"""
with candidata as (
  select j.job_id
  from ops.jobs j
  where (j.status = 'PENDING'
         or (j.status = 'RETRY_WAIT' and j.next_attempt_at <= now())
         or (j.status = 'RUNNING' and j.lease_until < now()))
    and (%(etapas)s::text[] is null or j.stage = any(%(etapas)s::text[]))
    and not exists (select 1 from ops.jobs r
                    where r.lock_key = j.lock_key and r.job_id <> j.job_id
                      and r.status = 'RUNNING' and r.lease_until >= now())
  order by j.stage_order, j.priority desc, j.seq, j.created_at
  limit 1
  for update skip locked
)
update ops.jobs j
   set status = 'RUNNING', locked_by = %(yo)s, lease_until = now() + make_interval(secs => %(lease)s),
       attempt_count = j.attempt_count + 1, started_at = now(), updated_at = now()
from candidata c
where j.job_id = c.job_id
returning {", ".join("j." + c.strip() for c in _COLS.split(","))}
"""


def _fila_a_trabajo(r: dict[str, Any]) -> Trabajo:
    return Trabajo(job_id=r["job_id"], etapa=r["stage"], sujeto=r["subject"], clave=r["lock_key"],
                   huella=r["input_fingerprint"], tag=r["tag"], rev=r["rev"], equipment_id=r["equipment_id"],
                   orden=r["seq"], datos=r["payload"] or {}, prioridad=r["priority"], estado=r["status"],
                   intentos=r["attempt_count"], max_intentos=r["max_attempts"], siguiente=r["next_attempt_at"],
                   reservado_por=r["locked_by"], reserva_hasta=r["lease_until"], error_tipo=r["last_error_type"],
                   error=r["last_error_detail"], resultado=r["result"], creado=r["created_at"])


def _fila(t: Trabajo) -> dict[str, Any]:
    return {"job_id": t.job_id, "stage": t.etapa, "stage_order": ORDEN_ETAPA[t.etapa], "subject": t.sujeto,
            "lock_key": t.clave, "tag": t.tag, "rev": None if t.rev is None else str(t.rev),
            "equipment_id": t.equipment_id, "seq": int(t.orden or 0), "input_fingerprint": t.huella,
            "payload": t.datos or {}, "priority": int(t.prioridad or 0)}


class ColaPostgres:
    """``ops.jobs`` en el Postgres de ``url`` (DATABASE_URL). Cada operación es su propia transacción; las reservas se
    serializan con un candado de transacción para que la comprobación de ``lock_key`` no tenga carreras. El latido usa
    otra conexión (corre en otro hilo) y la escucha (LISTEN) otra más."""

    persistente = True

    def __init__(self, url: str, nombre: str = "worker", *, lease_s: float = 900, max_intentos: int = 3,
                 espera_base_s: float = 30):
        self.url, self.nombre = url, nombre
        self.lease_s, self.max_intentos, self.espera_base_s = lease_s, max_intentos, espera_base_s
        self._conn = self._conn_latido = self._conn_escucha = None

    # ------------------------------------------------------------ conexiones

    def _conectar(self):
        import psycopg
        from psycopg.rows import dict_row
        from psycopg.types.string import TextLoader

        c = psycopg.connect(self.url, autocommit=True, prepare_threshold=None, row_factory=dict_row,
                            application_name=f"vellum-worker {self.nombre}"[:63])
        c.adapters.register_loader("uuid", TextLoader)
        return c

    def _c(self):
        if self._conn is None or self._conn.closed or self._conn.broken:
            self._conn = self._conectar()
        return self._conn

    def comprobar(self) -> None:
        """Falla si no está la migración ops."""
        if self._c().execute("select to_regclass('ops.jobs') as t").fetchone()["t"] is None:
            raise RuntimeError("Falta la tabla ops.jobs: aplica la migración 20261129200000_ops (make db-push)")

    # ------------------------------------------------------------ operaciones

    def encolar(self, trabajos: list[Trabajo]) -> int:
        if not trabajos:
            return 0
        filas = json.dumps([_fila(t) for t in trabajos], default=str)
        return len(self._c().execute(_INSERTAR, {"filas": filas, "max": self.max_intentos}).fetchall())

    def reservar(self, etapas: tuple[str, ...] | None = None) -> Trabajo | None:
        c = self._c()
        with c.transaction():
            c.execute("select pg_advisory_xact_lock(%s)", (CLAVE_RESERVA,))
            c.execute(_AGOTADAS)
            r = c.execute(_RESERVAR, {"etapas": list(etapas) if etapas else None, "yo": self.nombre,
                                      "lease": self.lease_s}).fetchone()
            if r is None:
                return None
            t = _fila_a_trabajo(r)
            c.execute("update ops.job_attempts set status = 'LOST', finished_at = now() "
                      "where job_id = %s and status = 'RUNNING'", (t.job_id,))
            c.execute("insert into ops.job_attempts (attempt_id, job_id, attempt, worker) values (%s, %s, %s, %s) "
                      "on conflict (attempt_id) do update set status = 'RUNNING', worker = excluded.worker, "
                      "started_at = now(), finished_at = null, error_type = null, error_detail = null",
                      (t.intento_id, t.job_id, t.intentos, self.nombre))
        return t

    def renovar(self, t: Trabajo) -> bool:
        """Desde el hilo del latido: con su propia conexión."""
        if self._conn_latido is None or self._conn_latido.closed or self._conn_latido.broken:
            self._conn_latido = self._conectar()
        cur = self._conn_latido.execute(
            "update ops.jobs set lease_until = now() + make_interval(secs => %s), updated_at = now() "
            "where job_id = %s and locked_by = %s and status = 'RUNNING'", (self.lease_s, t.job_id, self.nombre))
        return cur.rowcount == 1

    def _cerrar(self, t: Trabajo, sql: str, args: dict[str, Any], estado_intento: str,
                tipo: str | None = None, detalle: str | None = None) -> dict[str, Any] | None:
        c = self._c()
        with c.transaction():
            r = c.execute(sql + " where job_id = %(id)s and locked_by = %(yo)s and status = 'RUNNING' returning status",
                          {**args, "id": t.job_id, "yo": self.nombre}).fetchone()
            if r is not None:
                c.execute("update ops.job_attempts set status = %s, error_type = %s, error_detail = %s, "
                          "finished_at = now() where attempt_id = %s",
                          (estado_intento, tipo, (detalle or None) and detalle[:8000], t.intento_id))
        return r

    def terminar(self, t: Trabajo, resultado: dict[str, Any] | None = None) -> bool:
        return self._cerrar(t, "update ops.jobs set status = 'SUCCEEDED', result = %(res)s::jsonb, "
                               "last_error_type = null, last_error_detail = null, locked_by = null, "
                               "lease_until = null, finished_at = now(), updated_at = now()",
                            {"res": json.dumps(resultado or {}, default=str)}, "SUCCEEDED") is not None

    def cancelar(self, t: Trabajo, motivo: str) -> bool:
        return self._cerrar(t, "update ops.jobs set status = 'CANCELLED', result = %(res)s::jsonb, locked_by = null, "
                               "lease_until = null, finished_at = now(), updated_at = now()",
                            {"res": json.dumps({"motivo": motivo})}, "CANCELLED") is not None

    def fallar(self, t: Trabajo, tipo: str, detalle: str, *, reintentable: bool = True) -> str | None:
        r = self._cerrar(t, """update ops.jobs set
              status = case when %(re)s and attempt_count < max_attempts then 'RETRY_WAIT' else 'DEAD_LETTER' end,
              next_attempt_at = case when %(re)s and attempt_count < max_attempts
                                     then now() + make_interval(secs => %(base)s * power(4, greatest(attempt_count - 1, 0)))
                                end,
              finished_at = case when %(re)s and attempt_count < max_attempts then null else now() end,
              last_error_type = %(tipo)s, last_error_detail = %(det)s, locked_by = null, lease_until = null,
              updated_at = now()""",
                         {"re": reintentable, "base": self.espera_base_s, "tipo": tipo, "det": (detalle or "")[:8000]},
                         "FAILED", tipo, detalle)
        return r["status"] if r else None

    def estado(self) -> list[dict[str, Any]]:
        return self._c().execute("select stage, status, count(*)::int as n from ops.jobs group by stage, stage_order, "
                                 "status order by stage_order, status").fetchall()

    def fallidos(self, limite: int = 20) -> list[dict[str, Any]]:
        return self._c().execute(
            "select job_id, stage, subject, status, attempt_count, next_attempt_at, last_error_type, last_error_detail "
            "from ops.jobs where status in ('DEAD_LETTER', 'RETRY_WAIT') order by updated_at desc limit %s",
            (limite,)).fetchall()

    def reintentar(self, *, job_ids: list[str] | None = None, etapa: str | None = None,
                   estados: tuple[str, ...] = ("DEAD_LETTER",)) -> int:
        return self._c().execute(
            "update ops.jobs set status = 'PENDING', attempt_count = 0, next_attempt_at = null, last_error_type = null, "
            "last_error_detail = null, finished_at = null, updated_at = now() "
            "where status = any(%(est)s) and (%(ids)s::text[] is null or job_id = any(%(ids)s::text[])) "
            "and (%(etapa)s::text is null or stage = %(etapa)s)",
            {"est": list(estados), "ids": job_ids or None, "etapa": etapa}).rowcount

    # ------------------------------------------------------------ escucha

    def escuchar(self) -> bool:
        """LISTEN vellum_worker en su propia conexión. False si no se puede (p. ej. pooler en modo transacción)."""
        try:
            if self._conn_escucha is None or self._conn_escucha.closed or self._conn_escucha.broken:
                self._conn_escucha = self._conectar()
                self._conn_escucha.execute("listen vellum_worker")
            return True
        except Exception:  # noqa: BLE001 — sin escucha se planifica por tiempo
            self._conn_escucha = None
            return False

    def esperar(self, segundos: float) -> bool:
        """Espera un aviso o ``segundos``. True si llegó un aviso."""
        if not self.escuchar():
            import time
            time.sleep(segundos)
            return False
        try:
            avisos = list(self._conn_escucha.notifies(timeout=segundos, stop_after=1))
            if avisos:      # los que lleguen justo detrás no hacen falta: se planifica todo de una vez
                list(self._conn_escucha.notifies(timeout=0.2))
            return bool(avisos)
        except Exception:  # noqa: BLE001 — la conexión se cayó: se reabre en la siguiente
            self._conn_escucha = None
            return False

    def cerrar(self) -> None:
        for c in (self._conn, self._conn_latido, self._conn_escucha):
            if c is not None:
                try:
                    c.close()
                except Exception:  # noqa: BLE001
                    pass
        self._conn = self._conn_latido = self._conn_escucha = None

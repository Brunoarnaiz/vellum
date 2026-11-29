"""La cola del worker (ops.jobs): las mismas reglas en memoria y en Postgres (este, con VELLUM_TEST_DATABASE_URL)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from vellum.core.orquestador.worker.cola import ColaMemoria, ColaPostgres, Trabajo, espera, job_id_de


class Reloj:
    def __init__(self):
        self.t = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)

    def __call__(self):
        return self.t

    def pasar(self, s: float):
        self.t += timedelta(seconds=s)


class Memoria:
    """Adaptador de la cola en memoria con su reloj."""

    def __init__(self, nombre="w1"):
        self.reloj = Reloj()
        self.cola = ColaMemoria(nombre, lease_s=60, max_intentos=3, espera_base_s=30, reloj=self.reloj)

    def otro(self, nombre):
        o = ColaMemoria(nombre, lease_s=60, max_intentos=3, espera_base_s=30, reloj=self.reloj)
        o.trabajos, o.intentos = self.cola.trabajos, self.cola.intentos
        return o

    def caducar_reserva(self, job_id):
        self.reloj.pasar(61)

    def vencer_espera(self, job_id):
        self.reloj.pasar(10_000)

    def fila(self, job_id):
        t = self.cola.trabajos[job_id]
        return {"status": t.estado, "attempt_count": t.intentos, "last_error_type": t.error_tipo,
                "next_attempt_at": t.siguiente, "result": t.resultado}

    def intentos(self, job_id):
        return [i["status"] for i in self.cola.intentos if i["job_id"] == job_id]


class Postgres:
    def __init__(self, url, nombre="w1"):
        self.url = url
        self.cola = ColaPostgres(url, nombre, lease_s=60, max_intentos=3, espera_base_s=30)
        self.cola._c().execute("truncate ops.jobs cascade")

    def otro(self, nombre):
        return ColaPostgres(self.url, nombre, lease_s=60, max_intentos=3, espera_base_s=30)

    def caducar_reserva(self, job_id):
        self.cola._c().execute("update ops.jobs set lease_until = now() - interval '1 second' where job_id = %s",
                               (job_id,))

    def vencer_espera(self, job_id):
        self.cola._c().execute("update ops.jobs set next_attempt_at = now() - interval '1 second' where job_id = %s",
                               (job_id,))

    def fila(self, job_id):
        return self.cola._c().execute("select status, attempt_count, last_error_type, next_attempt_at, result "
                                      "from ops.jobs where job_id = %s", (job_id,)).fetchone()

    def intentos(self, job_id):
        return [r["status"] for r in self.cola._c().execute(
            "select status from ops.job_attempts where job_id = %s order by attempt", (job_id,)).fetchall()]


@pytest.fixture(params=["memoria", "postgres"])
def c(request):
    if request.param == "memoria":
        yield Memoria()
        return
    p = Postgres(request.getfixturevalue("pg_preparada"))
    yield p
    p.cola.cerrar()


def trabajo(etapa="EXTRACT", sujeto="T-1 rev1", tag="T-1", orden=0, huella=None, prioridad=0) -> Trabajo:
    h = huella or f"{etapa}|{sujeto}"
    return Trabajo(job_id=job_id_de(etapa, h), etapa=etapa, sujeto=sujeto, clave=tag, huella=h, tag=tag,
                   orden=orden, prioridad=prioridad, datos={"x": 1})


def test_encolar_no_duplica(c):
    t = trabajo()
    assert c.cola.encolar([t, trabajo(sujeto="T-1 rev2", orden=2)]) == 2
    assert c.cola.encolar([t]) == 0
    r = c.cola.reservar()
    assert c.cola.terminar(r, {"ok": True})
    assert c.cola.encolar([t]) == 0                      # hecha: tampoco vuelve
    assert c.fila(t.job_id)["status"] == "SUCCEEDED"


def test_reserva_por_etapa_y_revision(c):
    c.cola.encolar([trabajo("IFC", "j1", tag="A"), trabajo("EXTRACT", "B rev2", tag="B", orden=2),
                    trabajo("EXTRACT", "C rev1", tag="C", orden=1), trabajo("PREPROCESS", "D", tag="D")])
    orden = []
    while (t := c.cola.reservar()) is not None:
        orden.append(t.sujeto)
        c.cola.terminar(t)
    assert orden == ["D", "C rev1", "B rev2", "j1"]


def test_la_prioridad_pasa_por_delante_dentro_de_la_etapa(c):
    c.cola.encolar([trabajo(sujeto="normal", tag="A"), trabajo(sujeto="urgente", tag="B", prioridad=5)])
    assert c.cola.reservar().sujeto == "urgente"


def test_un_equipo_no_corre_dos_ordenes_a_la_vez(c):
    c.cola.encolar([trabajo(sujeto="T-1 rev1", orden=1), trabajo(sujeto="T-1 rev2", orden=2),
                    trabajo(sujeto="T-2 rev1", tag="T-2", orden=1)])
    a = c.cola.reservar()
    otro = c.otro("w2")
    b = otro.reservar()
    assert (a.sujeto, b.sujeto) == ("T-1 rev1", "T-2 rev1")
    assert otro.reservar() is None                       # T-1 rev2 espera a que acabe T-1 rev1
    c.cola.terminar(a)
    assert otro.reservar().sujeto == "T-1 rev2"
    if hasattr(otro, "cerrar"):
        otro.cerrar()


def test_reintentos_con_espera_y_dead_letter(c):
    t = trabajo()
    c.cola.encolar([t])
    for intento in (1, 2):
        r = c.cola.reservar()
        assert r.intentos == intento
        assert c.cola.fallar(r, "ERROR", f"fallo {intento}") == "RETRY_WAIT"
        assert c.cola.reservar() is None                 # aún no toca
        c.vencer_espera(t.job_id)
    r = c.cola.reservar()
    assert c.cola.fallar(r, "ERROR", "fallo 3") == "DEAD_LETTER"
    f = c.fila(t.job_id)
    assert (f["status"], f["attempt_count"], f["last_error_type"], f["next_attempt_at"]) == ("DEAD_LETTER", 3, "ERROR", None)
    assert c.intentos(t.job_id) == ["FAILED", "FAILED", "FAILED"]
    assert c.cola.reservar() is None
    assert c.cola.reintentar() == 1
    assert c.cola.reservar().intentos == 1


def test_un_fallo_no_reintentable_va_directo_a_dead_letter(c):
    c.cola.encolar([trabajo()])
    assert c.cola.fallar(c.cola.reservar(), "HASH_MISMATCH", "otro JSON", reintentable=False) == "DEAD_LETTER"


def test_espera_creciente():
    assert [espera(n, 30) for n in (1, 2, 3)] == [30, 120, 480]


def test_una_reserva_caducada_la_retoma_otro_y_el_primero_ya_no_puede_cerrarla(c):
    t = trabajo()
    c.cola.encolar([t])
    a = c.cola.reservar()
    c.caducar_reserva(t.job_id)
    otro = c.otro("w2")
    b = otro.reservar()
    assert b.job_id == t.job_id and b.intentos == 2
    assert c.cola.terminar(a) is False                   # ya no es suya
    assert c.cola.renovar(a) is False
    assert otro.renovar(b) is True and otro.terminar(b, {"por": "w2"})
    assert c.intentos(t.job_id) == ["LOST", "SUCCEEDED"]
    if hasattr(otro, "cerrar"):
        otro.cerrar()


def test_si_el_worker_muere_en_cada_intento_acaba_en_dead_letter(c):
    t = trabajo()
    c.cola.encolar([t])
    for _ in range(3):
        assert c.cola.reservar() is not None
        c.caducar_reserva(t.job_id)
    assert c.cola.reservar() is None
    f = c.fila(t.job_id)
    assert (f["status"], f["last_error_type"]) == ("DEAD_LETTER", "LEASE_EXPIRED")
    assert c.intentos(t.job_id) == ["LOST", "LOST", "LOST"]


def test_cancelar_y_estado(c):
    c.cola.encolar([trabajo(), trabajo("IFC", "j1", tag="X")])
    c.cola.cancelar(c.cola.reservar(), "ya estaba hecha")
    assert c.fila(trabajo().job_id)["status"] == "CANCELLED"
    assert c.fila(trabajo().job_id)["result"] == {"motivo": "ya estaba hecha"}
    assert {(e["stage"], e["status"], e["n"]) for e in c.cola.estado()} == {("EXTRACT", "CANCELLED", 1),
                                                                            ("IFC", "PENDING", 1)}
    assert c.cola.reintentar(estados=("CANCELLED",)) == 1


def test_solo_las_etapas_pedidas(c):
    c.cola.encolar([trabajo("PREPROCESS", "A", tag="A"), trabajo("IFC", "j", tag="B")])
    assert c.cola.reservar(("IFC",)).sujeto == "j"


# ------------------------------------------------------------------------------------- solo Postgres

def test_el_esquema_ops_no_se_ve_desde_la_web(pg_preparada):
    import psycopg

    with psycopg.connect(pg_preparada, autocommit=True) as conn:
        for rol in ("anon", "authenticated"):
            conn.execute(f"set role {rol}")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute("select 1 from ops.jobs")
            conn.execute("reset role")


def test_un_documento_nuevo_avisa_al_worker(pg_preparada):
    import psycopg

    cola = ColaPostgres(pg_preparada, "w-aviso")
    try:
        assert cola.escuchar()
        with psycopg.connect(pg_preparada, autocommit=True) as conn:
            conn.execute("insert into public.equipment (equipment_id, tag) values ('eq-aviso', 'AVISO-1') "
                         "on conflict do nothing")
        assert cola.esperar(5) is True
        assert cola.esperar(0.3) is False                # los avisos ya se consumieron
    finally:
        cola.cerrar()
        with psycopg.connect(pg_preparada, autocommit=True) as conn:
            conn.execute("delete from public.equipment where equipment_id = 'eq-aviso'")

"""El worker: el bucle con etapas de prueba y, de punta a punta, con las etapas de verdad sobre PDF sintéticos (del
PDF subido al IFC publicado en ifc_models), con el almacén local y con Postgres."""
from __future__ import annotations

import pytest

from vellum.core.orquestador.worker import ColaMemoria, Config, Etapa, Salida, Trabajo, Worker
from vellum.core.orquestador.worker.cola import ColaPostgres, job_id_de


class Mundo:
    """Un almacén de juguete: una lista de cosas por etapa."""

    def __init__(self):
        self.por_hacer = {"A": ["x", "y"], "B": []}
        self.hechos = []
        self.fallos: dict[str, int] = {}

    def cerrar(self):
        pass


def etapas(mundo: Mundo, *, falla: dict[str, int] | None = None, obsoleta: set[str] = frozenset(),
           explota: set[str] = frozenset()):
    falla = falla or {}

    def plan(nombre):
        def f(db, cfg):
            return [Trabajo(job_id=job_id_de(nombre, s), etapa=nombre, sujeto=s, clave=s, huella=s, tag=s)
                    for s in db.por_hacer[{"PREPROCESS": "A", "EXTRACT": "B"}[nombre]]]
        return f

    def hacer_a(db, t, cfg):
        print(f"preprocesando {t.sujeto}")
        if t.sujeto in obsoleta:
            return Salida.obsoleto("ya estaba")
        if t.sujeto in explota:
            raise ValueError("PDF roto")
        db.por_hacer["A"].remove(t.sujeto)
        db.por_hacer["B"].append(t.sujeto)       # la etapa siguiente tiene trabajo
        return Salida.hecho(hecho=t.sujeto)

    def hacer_b(db, t, cfg):
        n = db.fallos.get(t.sujeto, 0)
        if n < falla.get(t.sujeto, 0):
            db.fallos[t.sujeto] = n + 1
            return Salida.fallo("ERROR", f"fallo {n + 1}")
        db.por_hacer["B"].remove(t.sujeto)
        db.hechos.append(t.sujeto)
        return Salida.hecho()

    return {"PREPROCESS": Etapa("PREPROCESS", plan("PREPROCESS"), hacer_a),
            "EXTRACT": Etapa("EXTRACT", plan("EXTRACT"), hacer_b)}


def worker(mundo, cola=None, **kw):
    return Worker(mundo, cola or ColaMemoria("w", espera_base_s=0), Config(), definiciones=etapas(mundo, **kw),
                  latido_s=0.05, log=lambda m: None)


def test_una_pasada_encadena_las_etapas():
    m = Mundo()
    w = worker(m)
    assert w.bucle(una_vez=True) == {"EXTRACT HECHO": 2, "PREPROCESS HECHO": 2}
    assert sorted(m.hechos) == ["x", "y"]
    assert w.pasada() == 0                               # la segunda no encuentra nada


def test_la_salida_de_la_fase_va_al_resultado():
    m = Mundo()
    w = worker(m)
    w.bucle(una_vez=True)
    t = next(t for t in w.cola.trabajos.values() if t.etapa == "PREPROCESS" and t.sujeto == "x")
    assert t.resultado["hecho"] == "x" and "preprocesando x" in t.resultado["salida"]


def test_reintenta_hasta_que_sale():
    m = Mundo()
    w = worker(m, falla={"x": 2})
    w.bucle(una_vez=True)
    assert sorted(m.hechos) == ["x", "y"]
    t = next(t for t in w.cola.trabajos.values() if t.etapa == "EXTRACT" and t.sujeto == "x")
    assert (t.estado, t.intentos) == ("SUCCEEDED", 3)


def test_una_excepcion_se_reintenta_y_acaba_en_dead_letter_sin_parar_lo_demas():
    m = Mundo()
    w = worker(m, explota={"x"})
    w.bucle(una_vez=True)
    t = next(t for t in w.cola.trabajos.values() if t.sujeto == "x")
    assert (t.estado, t.error_tipo, t.intentos) == ("DEAD_LETTER", "ERROR", 3)
    assert "ValueError: PDF roto" in t.error and "preprocesando x" in t.error
    assert m.hechos == ["y"]


def test_una_orden_obsoleta_se_cancela():
    m = Mundo()
    w = worker(m, obsoleta={"x"})
    w.bucle(una_vez=True)
    t = next(t for t in w.cola.trabajos.values() if t.sujeto == "x")
    assert t.estado == "CANCELLED" and t.resultado["motivo"] == "ya estaba"


def test_el_latido_renueva_la_reserva():
    m = Mundo()
    cola = ColaMemoria("w", lease_s=60)
    renovadas = []
    cola.renovar = lambda t: renovadas.append(t.job_id) or True

    import time

    def lenta(db, t, cfg):
        time.sleep(0.25)
        return Salida.hecho()

    defs = {"PREPROCESS": Etapa("PREPROCESS", etapas(m)["PREPROCESS"].planificar, lenta)}
    Worker(m, cola, Config(), definiciones=defs, latido_s=0.05, log=lambda _: None).bucle(una_vez=True)
    assert len(renovadas) >= 2


def test_parar_corta_la_espera_sin_aguardar_al_intervalo():
    """SIGTERM con el worker esperando avisos: sale en un segundo, no al acabar el intervalo."""
    import threading
    import time

    m = Mundo()
    w = worker(m)
    threading.Timer(0.3, lambda: setattr(w, "parar", True)).start()
    t0 = time.monotonic()
    w.bucle(intervalo_s=60)
    assert time.monotonic() - t0 < 3 and sorted(m.hechos) == ["x", "y"]


def test_tipo_de_error():
    import psycopg

    from vellum.core.orquestador.worker.bucle import tipo_de_error

    assert tipo_de_error(psycopg.OperationalError("se cayó")) == "TRANSIENT"
    assert tipo_de_error(ConnectionError()) == "TRANSIENT"
    assert tipo_de_error(KeyError("x")) == "ERROR"


# ------------------------------------------------------------------------------------- de punta a punta

GA = ["GENERAL ARRANGEMENT FOR VERTICAL VESSEL T-1", "SKIRT SUPPORT", "DESIGN CODE: ASME VIII DIV. 1",
      "FLANGES ASME B16.5", "NOZZLE N1 2\" 150# RF"]


def pdf(path, lines):
    """Un GA sintético con texto vectorial (ruta A: sin OCR), como los de tests/fase01_ingesta/test_cli.py."""
    import pymupdf

    d = pymupdf.open()
    page = d.new_page(width=842, height=595)
    for i, text in enumerate(lines):
        page.insert_text((50, 60 + 22 * i), text, fontsize=12)
    path.parent.mkdir(parents=True, exist_ok=True)
    d.save(path)
    d.close()
    return path


@pytest.fixture
def cola_de(almacen):
    url = getattr(almacen, "_database_url", None)
    if url:
        c = ColaPostgres(url, "w-e2e", espera_base_s=0)
        c._c().execute("truncate ops.jobs cascade")
    else:
        c = ColaMemoria("w-e2e", espera_base_s=0)
    yield c
    c.cerrar()


def test_de_punta_a_punta_del_pdf_subido_a_ifc_models(almacen, cola_de, tmp_path, monkeypatch):
    pytest.importorskip("ifctester")
    pytest.importorskip("ifcdiff")
    from vellum.fase01_ingesta import cli as f01
    from vellum.fase04_motor_ifc.compilacion import engine_version

    monkeypatch.setenv("VELLUM_OUT_DIR", str(tmp_path / "out"))
    reto = tmp_path / "reto" / "vessels" / "T-1"
    pdf(reto / "GAD_T-1_rev1.pdf", GA)
    pdf(reto / "GAD_T-1_rev2.pdf", GA + ["REV 2"])
    assert f01.main(["upload", str(tmp_path / "reto")], db=almacen) == 0
    assert f01.main(["register"], db=almacen) == 0

    cfg = Config(ocr="none", procesos=1, recortes=False, engine_version=engine_version())
    w = Worker(almacen, cola_de, cfg, log=lambda _: None)
    cuenta = w.bucle(una_vez=True)
    assert cuenta == {"CLASSIFY HECHO": 1, "EXTRACT HECHO": 2, "IFC HECHO": 2, "INFER HECHO": 2,
                      "PREPROCESS HECHO": 1}
    assert {d["ingest_status"] for d in almacen.leer("documents")} == {"PREPROCESSED"}
    assert almacen.contar("extractions") == 2 and almacen.contar("validated_extractions") == 2
    arts = almacen.leer("ifc_artifacts", ["rev", "status"])
    assert sorted(str(a["rev"]) for a in arts) == ["1", "2"]
    assert almacen.contar("revision_diffs") == 1         # la rev 2 se compiló después de la 1, con su delta
    # se publica justo lo que pasa los controles (un GA sintético tan pobre puede quedarse en DRAFT)
    publicados = {str(m["rev"]) for m in almacen.leer("ifc_models", ["rev"])}
    assert publicados == {str(a["rev"]) for a in arts if a["status"] == "VALIDATED"}

    # Nada más que hacer: la segunda pasada no encola ni ejecuta
    assert Worker(almacen, cola_de, cfg, log=lambda _: None).bucle(una_vez=True) == {}

    # Una revisión nueva entra por el principio de la cadena
    pdf(reto / "GAD_T-1_rev3.pdf", GA + ["REV 3"])
    assert f01.main(["upload", str(tmp_path / "reto")], db=almacen) == 0
    assert f01.main(["register"], db=almacen) == 0
    cuenta = Worker(almacen, cola_de, cfg, log=lambda _: None).bucle(una_vez=True)
    assert cuenta.get("IFC HECHO") == 1 and "IFC FALLO" not in cuenta
    assert almacen.contar("ifc_artifacts") == 3 and almacen.contar("revision_diffs") == 2

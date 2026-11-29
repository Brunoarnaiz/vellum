"""core/almacen: el almacén local y el de Postgres se comportan igual.

El de Postgres solo corre con VELLUM_TEST_DATABASE_URL (ver tests/conftest.py).
"""

from __future__ import annotations

import datetime as dt

import pytest

from vellum.core.almacen import AlmacenError, AlmacenLocal, AlmacenSupabase, conectar
from vellum.core.almacen.esquema import leer_esquema, leer_semillas


@pytest.fixture
def db(almacen):
    return almacen


def doc(i: int, **kw) -> dict:
    return {"doc_id": f"d{i}", "tag": "X-1", "file_name": f"GAD_X-1_rev{i}.pdf", "rev": i, "ingest_status": "UPLOADED",
            "languages": ["EN", "ES"], "uploaded_at": dt.datetime(2026, 11, 28, 12, 0, tzinfo=dt.timezone.utc), **kw}


def test_conectar_elige_el_almacen(tmp_path):
    assert isinstance(conectar(f"local:{tmp_path}"), AlmacenLocal)
    with pytest.raises(AlmacenError, match="DATABASE_URL"):
        conectar("supabase")                      # el conftest quita las variables del .env
    with pytest.raises(AlmacenError, match="desconocido"):
        conectar("databricks")


def test_el_almacen_local_nace_con_los_datos_iniciales(tmp_path):
    perfiles = {p["profile_id"]: p for p in AlmacenLocal(tmp_path).leer("processing_profiles")}
    assert set(perfiles) == {"STATIC_VESSEL", "STATIC_TANK", "ROTATING_GENERIC", "GENERIC"}
    assert perfiles["STATIC_TANK"]["match_classes"] == ["TANK"] and perfiles["GENERIC"]["is_fallback"] is True
    assert len(leer_semillas()["processing_profiles"]) == 4


def test_esquema_lee_las_tablas_de_la_migracion():
    esquema = leer_esquema()
    assert esquema["documents"].clave == ["doc_id"]
    assert "storage_path" in esquema["documents"].columnas
    assert esquema["text_spans"].columnas["bbox_pt"] == "jsonb"
    assert esquema["detected_tables"].columnas["header"] == "text[]"


def test_guardar_inserta_y_actualiza_solo_lo_pedido(db):
    db.guardar("documents", [doc(1), doc(2)], "doc_id")
    db.guardar("documents", [doc(1, ingest_status="PREPROCESSED", tag="OTRO")], "doc_id", ["ingest_status"])
    filas = {f["doc_id"]: f for f in db.leer("documents")}
    assert filas["d1"]["ingest_status"] == "PREPROCESSED" and filas["d1"]["tag"] == "X-1"
    assert filas["d1"]["languages"] == ["EN", "ES"] and filas["d2"]["rev"] == 2
    db.guardar("documents", [doc(2, rev=7)], "doc_id")          # sin actualizar: no toca la existente
    assert db.leer("documents", ["rev"], igual={"doc_id": "d2"}) == [{"rev": 2}]


def test_guardar_filas_con_columnas_distintas_no_pisa_lo_que_no_traen(db):
    """Filas nuevas completas junto a filas existentes con solo algunas columnas (el linaje del registro)."""
    db.guardar("documents", [doc(1, rev=3, is_latest=True)], "doc_id")
    db.guardar("documents", [doc(2), {"doc_id": "d1", "is_latest": False}], "doc_id", ["is_latest", "rev"])
    filas = {f["doc_id"]: f for f in db.leer("documents")}
    assert (filas["d1"]["rev"], filas["d1"]["is_latest"]) == (3, False)
    assert filas["d2"]["rev"] == 2


def test_filtros_contar_y_orden(db):
    db.guardar("documents", [doc(1), doc(2, tag=None), doc(3)], "doc_id")
    assert db.contar("documents") == 3
    assert db.contar("documents", igual={"tag": None}) == 1
    assert [f["doc_id"] for f in db.leer("documents", ["doc_id"], en={"doc_id": ["d3", "d1"]}, orden=["rev"])] == ["d1", "d3"]
    assert db.leer("documents", en={"doc_id": []}) == []


def test_actualizar_por_grupos_de_columnas(db):
    db.guardar("documents", [doc(1), doc(2)], "doc_id")
    db.actualizar("documents", [{"doc_id": "d1", "ingest_status": "FAILED", "ingest_error": "x"},
                                {"doc_id": "d2", "page_count": 3},
                                {"doc_id": "nadie", "page_count": 9}], "doc_id")
    filas = {f["doc_id"]: f for f in db.leer("documents")}
    assert (filas["d1"]["ingest_status"], filas["d1"]["ingest_error"], filas["d1"]["page_count"]) == ("FAILED", "x", None)
    assert filas["d2"]["page_count"] == 3 and filas["d2"]["ingest_status"] == "UPLOADED"
    assert db.contar("documents") == 2


def test_columna_desconocida_es_un_error(db):
    with pytest.raises(AlmacenError, match="volume_path"):
        db.guardar("documents", [doc(1, volume_path="/Volumes/x")], "doc_id")
    with pytest.raises(AlmacenError):
        db.leer("no_existe")


def test_jsonb_y_arrays_ida_y_vuelta(db):
    db.guardar("documents", [doc(1)], "doc_id")
    db.guardar("pages", [{"page_id": "p1", "doc_id": "d1", "page_no": 1}], "page_id")
    caja = {"x0": 1.5, "y0": 2.0, "x1": 3.25, "y1": 4.0}
    db.guardar("detected_tables", [{"table_id": "t1", "page_id": "p1", "doc_id": "d1", "bbox_pt": caja,
                                    "header": ["MARK", "SIZE"], "cells": [["N1", "2\""], ["N2", None]]}], "table_id")
    t = db.leer("detected_tables", igual={"table_id": "t1"})[0]
    assert t["bbox_pt"] == caja and t["header"] == ["MARK", "SIZE"] and t["cells"] == [["N1", "2\""], ["N2", None]]


def test_transaccion_todo_o_nada(db):
    db.guardar("documents", [doc(1)], "doc_id")
    with pytest.raises(RuntimeError):
        with db.transaccion():
            db.actualizar("documents", [{"doc_id": "d1", "ingest_status": "PREPROCESSED"}], "doc_id")
            db.guardar("documents", [doc(2)], "doc_id")
            raise RuntimeError("falla a mitad")
    assert db.contar("documents") == 1
    assert db.leer("documents", ["ingest_status"]) == [{"ingest_status": "UPLOADED"}]


def test_borrar_pide_filtro_o_todo(db):
    db.guardar("documents", [doc(1), doc(2)], "doc_id")
    with pytest.raises(AlmacenError):
        db.borrar("documents")
    assert db.borrar("documents", en={"doc_id": ["d1"]}) == 1
    assert db.borrar("documents", todo=True) == 1


def test_ficheros_locales(tmp_path):
    db = AlmacenLocal(tmp_path / "a")
    src = tmp_path / "x.pdf"
    src.write_bytes(b"%PDF")
    db.subir_varios("documents", [(src, "datos_reto/v/X-1/GAD_X-1_rev1.pdf"), (src, "datos_reto/v/X-1/HDM_X-1.pdf")])
    assert db.listar("documents", "datos_reto") == [("datos_reto/v/X-1/GAD_X-1_rev1.pdf", 4),
                                                    ("datos_reto/v/X-1/HDM_X-1.pdf", 4)]
    assert db.bajar("documents", "datos_reto/v/X-1/HDM_X-1.pdf").read_bytes() == b"%PDF"
    assert db.borrar_ficheros("documents", "datos_reto/v") == 2
    with pytest.raises(AlmacenError):
        db.subir("nada", "a.pdf", src)


def test_postgres_ciclo_regiones_tablas_en_una_transaccion(pg_preparada, tmp_path):
    """page_regions ↔ detected_tables se apuntan entre sí: entra todo en la misma transacción."""
    db = AlmacenSupabase(pg_preparada, None, None, tmp_path)
    db.guardar("documents", [doc(9)], "doc_id")
    db.guardar("pages", [{"page_id": "p9", "doc_id": "d9", "page_no": 1}], "page_id", "*")
    with db.transaccion():
        db.guardar("page_regions", [{"region_id": "g9", "page_id": "p9", "doc_id": "d9", "table_id": "t9"}], "region_id")
        db.guardar("detected_tables", [{"table_id": "t9", "page_id": "p9", "doc_id": "d9", "region_id": "g9"}],
                   "table_id")
    assert db.contar("page_regions", igual={"table_id": "t9"}) == 1
    import psycopg
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.guardar("text_spans", [{"span_id": "s1", "page_id": "no-existe", "doc_id": "d9"}], "span_id")
    db.cerrar()


def test_si_la_red_corta_la_conexion_la_siguiente_operacion_reconecta(db):
    """Un corte de red (SSL EOF contra el pooler) dejaba la conexión cerrada y todo lo que venía después fallaba con
    «the connection is closed»: ahora la siguiente operación abre una conexión nueva."""
    from vellum.core.almacen import AlmacenSupabase
    if not isinstance(db, AlmacenSupabase):
        pytest.skip("solo el almacén de Postgres tiene conexión")
    db._db().close()
    assert db.leer("processing_profiles", ["profile_id"])

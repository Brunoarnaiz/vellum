"""Órdenes, ejecución y escritura en extractions: con el almacén local y con Postgres (claves foráneas incluidas).

Un equipo sintético con tres GA (rev1 y rev2 preprocesados, rev3 solo subido) y un HDM sin revisión. Lo que sustituye
a la cola de hack-tc03 (extract/worker.py): órdenes calculadas al vuelo, pendientes, ids deterministas, una extracción
vigente por equipo y revisión, y fallos que no escriben en extractions.
"""

from __future__ import annotations

import json
import os
import shutil

import pytest

from vellum.core.contrato.capas import validate_readings
from vellum.fase02_extraccion import cli
from vellum.fase02_extraccion import extraccion as X
from vellum.fase02_extraccion import ordenes as O
from vellum.fase02_extraccion.determinista import DeterministicExtractor

TAG, EQ = "EJ-V-1", "eq-ej-v-1"


def bb(x0, y0, x1, y1):
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1}


def _page(doc: str, rev: int) -> str:
    return f"{doc}_p001_v1"


def sembrar(db, data_alert: bool = False) -> None:
    """Lo que dejaría la fase 01 para el equipo: equipo clasificado, documentos, páginas, texto y una tabla."""
    docs = [
        {"doc_id": "ga-1", "rev": 1, "is_latest": False, "ingest_status": "PREPROCESSED", "doc_type": "GA"},
        {"doc_id": "ga-2", "rev": 2, "is_latest": True, "ingest_status": "PREPROCESSED", "doc_type": "GA"},
        {"doc_id": "ga-3", "rev": 3, "is_latest": False, "ingest_status": "UPLOADED", "doc_type": "GA"},
        {"doc_id": "hdm", "rev": None, "is_latest": True, "ingest_status": "PREPROCESSED", "doc_type": "DATASHEET"},
    ]
    filas_docs = [{**d, "tag": TAG, "equipment_id": EQ, "doc_type_hint": d["doc_type"], "file_ext": "pdf",
                   "file_name": (f"GAD_{TAG}_rev{d['rev']}.pdf" if d["doc_type"] == "GA" else f"HDM_{TAG}.pdf"),
                   "storage_path": f"datos_reto/{d['doc_id']}.pdf", "data_alert": data_alert} for d in docs]
    pages, spans, tables = [], [], []
    for doc, rev in (("ga-1", 1), ("ga-2", 2)):
        pid = _page(doc, rev)
        pages.append({"page_id": pid, "doc_id": doc, "tag": TAG, "rev": rev, "page_no": 1, "preproc_version": "v1",
                      "route": "PDF_TEXT", "text_quality": "TEXT_OK", "median_font_pt": 9.5})
        el2 = "EL.+3200" if rev == 1 else "EL.+3300"        # la rev2 sube N2
        textos = [("N1", 100, 92, 20), ("EL.+1500", 100, 108, 40), ("N2", 200, 200, 20), (el2, 225, 200, 40),
                  ("T.L.", 100, 290, 20), ("EL.±0.00", 100, 302, 40), ("D.I./I.D. O", 300, 400, 40),
                  ("1600", 345, 400, 20), ("SEMI-ELLIPTICAL HEAD 2:1 INS.ø 1600 THK. MIN. 12", 300, 50, 150),
                  ("SEMI-ELLIPTICAL HEAD 2:1 INS.ø 1600 THK. MIN. 14", 300, 700, 150), ("SKIRT", 300, 750, 20),
                  ("DESIGN PRESSURE", 600, 100, 70), ("8,5 barg", 700, 100, 20)]
        for i, (t, x, y, w) in enumerate(textos, 1):
            spans.append({"span_id": f"{pid}_s{i:05d}", "page_id": pid, "doc_id": doc, "tag": TAG, "rev": rev,
                          "text": t, "text_raw": t, "bbox_pt": bb(x, y, x + w, y + 8), "angle_deg": 0.0,
                          "is_visible": True, "decode_method": "NONE", "source": "PDF_TEXT", "token_kind": "TEXT"})
        hdr = ["MARK", "SIZE", "RATING", "TYPE", "SERVICE"]
        tables.append({"table_id": f"{pid}_t00", "page_id": pid, "doc_id": doc, "tag": TAG, "rev": rev,
                       "bbox_pt": bb(800, 50, 1100, 120), "table_kind_guess": "NOZZLE_SCHEDULE", "method": "PDF_TEXT",
                       "header": hdr, "column_roles": hdr, "n_rows": 3, "n_cols": 5, "header_levels": 1,
                       "cells": [hdr, ["N1", '6"', "300#", "WN RF", "INLET"], ["N2-3", '2"', "300#", "LWN RF", "LEVEL"]]})
    with db.transaccion():
        db.guardar("equipment", [{"equipment_id": EQ, "tag": TAG, "family": "STATIC", "equipment_class": "VERTICAL_VESSEL",
                                  "support_type": "SKIRT", "profile_id": "STATIC_VESSEL", "label_version": 1,
                                  "classification_status": "AUTO_OK"}], "equipment_id")
        db.guardar("documents", filas_docs, "doc_id")
        db.guardar("pages", pages, "page_id")
        db.guardar("detected_tables", tables, "table_id")
        db.guardar("text_spans", spans, "span_id")


# ------------------------------------------------------------------ órdenes
def test_ordenes_y_pendientes(almacen):
    sembrar(almacen)
    jobs = O.ordenes(almacen)
    assert [(j["rev"], j["job_type"], j["ga_doc_id"], j["hdm_doc_id"]) for j in jobs] == [
        (1, "INITIAL", "ga-1", "hdm"), (2, "REVISION", "ga-2", "hdm"), (3, "REVISION", "ga-3", "hdm")]
    assert jobs[1]["base_job_id"] == jobs[0]["job_id"] and "sin VESOR" in jobs[0]["warnings"]
    assert [j["job_id"] for j in O.ordenes(almacen)] == [j["job_id"] for j in jobs], "job_id determinista"
    pend = X.pendientes(almacen, jobs)
    assert [j["rev"] for j in pend] == [1, 2], "el GA de la rev3 aún no está preprocesado"


def test_equipo_sin_perfil_no_tiene_orden(almacen):
    sembrar(almacen)
    almacen.actualizar("equipment", [{"equipment_id": EQ, "profile_id": None}], "equipment_id")
    assert O.ordenes(almacen) == []
    assert [e["tag"] for e in O.sin_perfil(almacen)] == [TAG]


# ------------------------------------------------------------------ ejecución y escritura
def test_extrae_guarda_y_repetir_no_duplica(almacen):
    sembrar(almacen)
    done = X.run(almacen, X.pendientes(almacen, O.ordenes(almacen)), DeterministicExtractor(), verbose=False)
    assert [d["status"] for d in done] == ["EXTRACTED", "EXTRACTED"]
    rows = sorted(almacen.leer("extractions"), key=lambda r: r["rev"])
    assert [(r["rev"], r["status"], r["profile_id"], r["equipment_id"]) for r in rows] == [
        (1, "EXTRACTED", "STATIC_VESSEL", EQ), (2, "EXTRACTED", "STATIC_VESSEL", EQ)]
    for r in rows:
        assert validate_readings(r["payload"]) == []
        assert r["n_fields"] == len(r["payload"]["readings"]) and r["extractor_version"] == DeterministicExtractor.version
        assert r["job_id"] and r["attempt_id"] is None and r["json_sha256"]
        guardado = json.loads(almacen.bajar("extractions", r["json_path"]).read_text())
        assert guardado == r["payload"]
    e2 = {(x["key"], x["field"]): x["value"] for x in rows[1]["payload"]["readings"] if x["entity"] == "NOZZLE"}
    assert e2[("N2", "elevation")] == 3300 and e2[("N1", "size")] == 6
    # repetir: nada pendiente, y forzar las mismas órdenes no cambia nada
    assert X.pendientes(almacen, O.ordenes(almacen)) == []
    X.run(almacen, [j for j in O.ordenes(almacen) if j["rev"] in (1, 2)], DeterministicExtractor(), verbose=False)
    assert sorted(r["extraction_id"] for r in almacen.leer("extractions")) == sorted(r["extraction_id"] for r in rows)


def test_extraccion_nueva_deja_la_anterior_superseded(almacen):
    sembrar(almacen)
    X.run(almacen, X.pendientes(almacen, O.ordenes(almacen)), DeterministicExtractor(), verbose=False)
    viejas = {r["extraction_id"] for r in almacen.leer("extractions")}
    # cambia la clasificación (label_version): las órdenes son otras, pero sin --all no se reextrae solo
    almacen.actualizar("equipment", [{"equipment_id": EQ, "label_version": 2}], "equipment_id")
    assert X.pendientes(almacen, O.ordenes(almacen)) == []
    nuevas = X.pendientes(almacen, O.ordenes(almacen), todas=True)
    assert [j["rev"] for j in nuevas] == [1, 2]
    X.run(almacen, nuevas, DeterministicExtractor(), verbose=False)
    st = {r["extraction_id"]: r["status"] for r in almacen.leer("extractions")}
    assert {st[i] for i in viejas} == {"SUPERSEDED"} and len(st) == 4
    assert {r["extraction_id"] for r in X.vigentes(almacen)} == {X.extraction_id(j) for j in nuevas}


def test_hoja_de_datos_sin_preprocesar_no_entra_y_al_llegar_reextrae(almacen):
    """Un HDM sin páginas no va en la orden (el JSON crudo no puede citarlo como fuente); cuando se preprocesa, las
    órdenes cambian de documentos y vuelven a estar pendientes sin --all."""
    sembrar(almacen)
    almacen.actualizar("documents", [{"doc_id": "hdm", "ingest_status": "UPLOADED"}], "doc_id")
    jobs = [j for j in O.ordenes(almacen) if j["rev"] in (1, 2)]
    assert [j["hdm_doc_id"] for j in jobs] == [None, None]
    assert "HDM sin preprocesar (UPLOADED)" in jobs[0]["warnings"]
    X.run(almacen, X.pendientes(almacen, O.ordenes(almacen)), DeterministicExtractor(), verbose=False)
    primeras = {r["extraction_id"] for r in almacen.leer("extractions")}
    assert all("hdm" not in X.documentos_de(r) for r in almacen.leer("extractions"))
    assert X.pendientes(almacen, O.ordenes(almacen)) == []

    almacen.actualizar("documents", [{"doc_id": "hdm", "ingest_status": "PREPROCESSED"}], "doc_id")
    nuevas = X.pendientes(almacen, O.ordenes(almacen))
    assert [(j["rev"], j["hdm_doc_id"]) for j in nuevas] == [(1, "hdm"), (2, "hdm")]
    X.run(almacen, nuevas, DeterministicExtractor(), verbose=False)
    assert {r["extraction_id"]: r["status"] for r in almacen.leer("extractions") if r["extraction_id"] in primeras} \
        == {i: "SUPERSEDED" for i in primeras}
    assert all("hdm" in X.documentos_de(r) for r in X.vigentes(almacen))
    assert X.pendientes(almacen, O.ordenes(almacen)) == []


def test_documentos_leidos_de_una_extraccion():
    """Un documento sin páginas al extraer (data_alert nulo en el JSON crudo) no cuenta como leído."""
    ex = {"payload": {"documents": [{"doc_id": "ga", "data_alert": False}, {"doc_id": "hdm", "data_alert": None},
                                    {"doc_id": "vesor", "data_alert": True}]}}
    assert X.documentos_de(ex) == {"ga", "vesor"} and X.documentos_de({}) == set()


def test_ga_sin_paginas_falla_y_no_escribe(almacen):
    sembrar(almacen)
    almacen.borrar("text_spans", igual={"doc_id": "ga-2"})
    almacen.borrar("detected_tables", igual={"doc_id": "ga-2"})
    almacen.borrar("pages", igual={"doc_id": "ga-2"})
    done = X.run(almacen, X.pendientes(almacen, O.ordenes(almacen)), DeterministicExtractor(), verbose=False)
    assert [(d["rev"], d["status"], d.get("error_type")) for d in done] == [
        (1, "EXTRACTED", None), (2, "FAILED", "PREPROC_MISSING")]
    assert [r["rev"] for r in almacen.leer("extractions")] == [1]


def test_json_que_no_cumple_el_contrato_no_se_escribe(almacen):
    sembrar(almacen)

    class Roto(DeterministicExtractor):
        def extract(self, ev, profile, equipment=None):
            out, trace = super().extract(ev, profile, equipment)
            out["readings"][1]["state"] = "QUIZA"
            return out, trace

    job = X.pendientes(almacen, O.ordenes(almacen))[0]
    done = X.run(almacen, [job], Roto(), verbose=False)
    assert done[0]["status"] == "FAILED" and done[0]["error_type"] == "SCHEMA_VIOLATION"
    assert almacen.contar("extractions") == 0
    assert almacen.listar("extractions"), "la copia en Storage queda para ver qué salió"


def test_texto_reparado_hereda_la_alerta(almacen):
    sembrar(almacen, data_alert=True)
    almacen.actualizar("text_spans", [{"span_id": s["span_id"], "decode_method": "FONT_MAP_FIX"}
                                      for s in almacen.leer("text_spans", ["span_id"])], "span_id")
    X.run(almacen, X.pendientes(almacen, O.ordenes(almacen)), DeterministicExtractor(), verbose=False)
    for r in almacen.leer("extractions"):
        assert all(d["data_alert"] for d in r["payload"]["documents"] if d["doc_type"] == "GA")
        assert any(x["method"] == "DECODED_TEXT" and x["data_alert"] for x in r["payload"]["readings"])


# ------------------------------------------------------------------ CLI
def test_cli(almacen, capsys):
    sembrar(almacen)
    assert cli.main(["ordenes"], db=almacen) == 0
    assert "2 pendientes" in capsys.readouterr().out
    assert cli.main(["run", "--dry-run"], db=almacen) == 0
    assert almacen.contar("extractions") == 0 and not almacen.listar("extractions")
    assert cli.main(["run"], db=almacen) == 0
    assert almacen.contar("extractions") == 2
    assert cli.main(["run"], db=almacen) == 0
    assert "Nada que extraer" in capsys.readouterr().out
    assert cli.main(["status"], db=almacen) == 0
    assert "rev2 EXTRACTED" in capsys.readouterr().out
    assert cli.main(["show", "--tag", TAG, "--rev", "2"], db=almacen) == 0
    out = capsys.readouterr().out
    assert "NOZZLE" in out and "elevation" in out
    assert cli.main(["show", "--tag", TAG, "--json"], db=almacen) == 0
    assert json.loads(capsys.readouterr().out)["rev"] == 2


# ------------------------------------------------------------------ evaluación
def test_evaluacion_frente_a_una_verdad(almacen, tmp_path):
    from vellum.fase02_extraccion.evaluacion import evaluate_store
    sembrar(almacen)
    X.run(almacen, X.pendientes(almacen, O.ordenes(almacen)), DeterministicExtractor(), verbose=False)
    verdad = {"boquillas": [
        {"marca": "N1", "tamano": 6, "clase": 300, "posicion": {"elevacion": 1500, "orientacion_deg": None}},
        {"marca": "N02", "tamano": 2, "clase": 300, "posicion": {"elevacion": 3300, "orientacion_deg": None}}],
        "geometria": {"virolas": [{"d_int": 1600}], "longitud_tl_tl": None,
                      "tapas": [{"tipo": "eliptica_2_1"}, {"tipo": "eliptica_2_1"}]}}
    (tmp_path / f"{TAG}_rev2.json").write_text(json.dumps(verdad))
    (tmp_path / "correcciones.json").write_text(json.dumps({f"{TAG}_rev2": {"boquillas": {"N2": {"size": 3}}}}))
    texto = evaluate_store(almacen, tmp_path)
    assert f"## {TAG} rev2" in texto
    assert "Boquilla · elevación: 2/2 correctos" in texto
    assert "Boquilla · tamaño: 1/2 correctos" in texto, "la corrección dice 3\": la lectura de 2\" cuenta como fallo"
    assert "Tipo de fondos: 1/1 correctos" in texto


# ------------------------------------------------------------------ pasada real (opcional)
@pytest.mark.skipif(not os.environ.get("VELLUM_TEST_ALMACEN"),
                    reason="sin VELLUM_TEST_ALMACEN (almacén local con la fase 01 de los vessels del reto)")
def test_pasada_real(tmp_path):
    from vellum.core.almacen import AlmacenLocal
    dst = tmp_path / "almacen"
    shutil.copytree(os.environ["VELLUM_TEST_ALMACEN"], dst, ignore=shutil.ignore_patterns(
        "extractions.json", "validated_extractions.json", "extracted_fields.json", "review_questions.json", "storage"))
    db = AlmacenLocal(dst)
    done = X.run(db, X.pendientes(db, O.ordenes(db)), DeterministicExtractor(), write=False, verbose=False)
    assert len(done) == 20 and all(d["status"] == "EXTRACTED" for d in done)

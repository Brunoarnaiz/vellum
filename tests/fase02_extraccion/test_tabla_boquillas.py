"""Tabla de boquillas y pesos: lo que no es una boquilla o no es un peso no debe llegar como tal al JSON crudo.

Casos reales de los planos de Técnicas Reunidas (29/11) con texto sintético: accesorios y boquillas anuladas que
salían como boquillas (y como preguntas al ingeniero), un ángulo compartido por varias marcas, el peso del caso
«upset», notas y cargas de cimentación leídas como pesos.
"""

from __future__ import annotations

from vellum.core.contrato.capas import validate_readings
from vellum.fase02_extraccion.determinista import DeterministicExtractor
from vellum.fase02_extraccion.evidencia import Evidence

GA, HDM = "doc-ga", "doc-hdm"
PROFILE = {"profile_id": "STATIC_VESSEL", "required_fields": []}
ROLES = ["MARK", "SIZE", "OD", "SCHEDULE", "RATING", "STANDARD", "TYPE", "FACING", "PROJECTION", "SERVICE", "REMARKS"]


def bb(x0, y0, x1, y1):
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1}


def span(doc, i, text, x, y, w=20, h=8):
    page = f"{doc}_p001_v1"
    return {"span_id": f"{page}_s{i:05d}", "page_id": page, "doc_id": doc, "text": text, "text_raw": text,
            "bbox_pt": bb(x, y, x + w, y + h), "angle_deg": 0.0, "is_visible": True, "decode_method": "NONE",
            "source": "PDF_TEXT", "token_kind": "TEXT"}


def tabla(doc, cells, roles=ROLES):
    return {"table_id": f"{doc}_p001_v1_t00", "page_id": f"{doc}_p001_v1", "doc_id": doc, "bbox_pt": bb(800, 50, 1100, 400),
            "table_kind_guess": "NOZZLE_SCHEDULE", "method": "PDF_TEXT", "header": roles, "column_roles": roles,
            "cells": cells}


def extraer(spans=(), tables=(), hdm_tables=(), clase="HORIZONTAL_VESSEL"):
    docs = {GA: {"doc_id": GA, "file_name": "GAD_T-1_rev2.pdf", "rev": 2, "data_alert": False}}
    roles = {GA: "GA"}
    pages = [{"page_id": f"{GA}_p001_v1", "doc_id": GA, "page_no": 1, "preproc_version": "v1", "route": "PDF_TEXT"}]
    if hdm_tables:
        docs[HDM] = {"doc_id": HDM, "file_name": "HDM_T-1.pdf", "rev": None, "data_alert": False}
        roles[HDM] = "HDM"
        pages.append({"page_id": f"{HDM}_p001_v1", "doc_id": HDM, "page_no": 1, "preproc_version": "v1",
                      "route": "PDF_TEXT"})
    job = {"job_id": "job-1", "tag": "T-1", "rev": 2, "profile_id": "STATIC_VESSEL", "ga_doc_id": GA,
           "hdm_doc_id": HDM if hdm_tables else None, "equipment_id": "eq-1", "preproc_version": "v1"}
    ev = Evidence(job=job, docs=docs, roles=roles, pages=pages, spans=list(spans),
                  tables=list(tables) + list(hdm_tables))
    out, trace = DeterministicExtractor().extract(ev, PROFILE, {"equipment_id": "eq-1", "equipment_class": clase})
    assert validate_readings(out) == []
    return out, trace


def boquillas(out):
    return sorted({r["key"] for r in out["readings"] if r["entity"] == "NOZZLE"})


def lect(out, key, fld):
    return [r for r in out["readings"] if (r["entity"], r["key"], r["field"]) == ("NOZZLE", key, fld)]


FILA = lambda m, size='2"', rating="150#", serv="VENT": [m, size, "", "", rating, "", "WN", "RF", "", serv, ""]  # noqa: E731
VACIA = lambda txt: ["", "", "", "", "", txt, "", "", "", "", ""]  # noqa: E731


def test_seccion_de_accesorios_no_son_boquillas():
    """30V07 / 31V07: «TOEBEHOREN – ACCESSORIES» y debajo X01 placa, X02 orejetas… (47T05: «other equipment»)."""
    cells = [VACIA("STOMPENLIJST"), ROLES, FILA("N1"), FILA("N2"), VACIA("TOEBEHOREN - ACCESSORIES"),
             ["X01", "1", "Name plate", "", "", "", "", "", "", "", ""], ["X02", "2", "Lifting lugs", "", "", "", "", "", "", "", ""]]
    out, trace = extraer(tables=[tabla(GA, cells)])
    assert boquillas(out) == ["N1", "N2"]
    assert any("2 filas de accesorios" in t for t in trace)


def test_otra_cabecera_de_boquillas_reabre_la_seccion():
    cells = [ROLES, FILA("N1"), VACIA("OTHER EQUIPMENT"), ["ES1", "4", "Grounding lugs", "", "", "", "", "", "", "", ""],
             VACIA("NOZZLE LIST (CONT.)"), FILA("N2")]
    out, _ = extraer(tables=[tabla(GA, cells)])
    assert boquillas(out) == ["N1", "N2"]


def test_boquilla_anulada_en_el_ga_no_existe_tampoco_en_la_hoja_de_datos():
    """31V07 rev2: «N5 (deleted)» y «K5 (Deleted)» en el GA; la hoja de datos, más antigua, aún lista N5 de 18"."""
    ga = tabla(GA, [ROLES, FILA("N1"), ["N5 (deleted)"] + [""] * 10, ["K5 (Deleted)"] + [""] * 10])
    hdm = tabla(HDM, [ROLES, FILA("N5", '18"', "150#", "PSV CONNECTION"), FILA("N1"), FILA("N2")])
    # una cota leída DESPUÉS de quitar las anuladas: su rid no puede repetir el de otra lectura (pasaba en 31V07)
    cota = [span(GA, 1, "N1", 100, 92), span(GA, 2, "EL.+1500", 100, 108, w=40)]
    out, trace = extraer(spans=cota, tables=[ga], hdm_tables=[hdm])
    assert boquillas(out) == ["N1", "N2"] and lect(out, "N1", "elevation")
    assert any("anuladas en el GA: K5, N5" in t for t in trace)


def test_na_en_tamano_y_brida_es_no_aplica():
    """30V07: sensores de temperatura de piel K2 y K4 con «NA» en tamaño y brida."""
    cells = [ROLES, ["K2", "NA", "", "", "", "", "NA", "", "", "Skin Temperature", ""]]
    out, _ = extraer(tables=[tabla(GA, cells)])
    assert [r["state"] for r in lect(out, "K2", "size")] == ["NOT_APPLICABLE"]
    assert [r["state"] for r in lect(out, "K2", "rating")] == ["NOT_APPLICABLE"]


def test_un_angulo_para_un_grupo_de_marcas():
    """KX-C-0001: «270º M6 M1» en la planta; antes solo M6 (la más cercana) se llevaba el ángulo."""
    cells = [ROLES, FILA("M1"), FILA("M6"), FILA("N1")]
    planta = [span(GA, 1, "0º", 500, 300), span(GA, 2, "90º", 680, 480), span(GA, 3, "180º", 500, 660),
              span(GA, 4, "270º", 320, 480), span(GA, 5, "M6", 345, 480, w=14), span(GA, 6, "M1", 364, 480, w=14),
              span(GA, 7, "N1", 520, 310, w=14)]
    out, _ = extraer(spans=planta, tables=[tabla(GA, cells)], clase="VERTICAL_VESSEL")
    assert {m: [r["value"] for r in lect(out, m, "orientation")] for m in ("M1", "M6")} == {"M1": [270.0], "M6": [270.0]}


def pesos(out, fld):
    return sorted(r["value"] for r in out["readings"] if (r["entity"], r["field"]) == ("WEIGHT", fld))


def test_pesos_upset_notas_y_cargas_no_son_el_peso():
    spans = [
        # KX-C-0001: tabla de pesos con el caso «upset» debajo del de operación
        span(GA, 1, "Operating Weight (Kg):", 559, 100, w=106), span(GA, 2, "165288", 778, 100, w=35),
        span(GA, 3, "Operating Weight - Upset Case (Kg):", 559, 115, w=168), span(GA, 4, "218252", 778, 115, w=35),
        # KW-C-0001: una nota del plano a la derecha de un rótulo de leyenda
        span(GA, 5, "Lifting Weight + Valves", 100, 200, w=80), span(GA, 6, "10.- OPEN NOZZLES TO BE CLOSED FOR", 190, 200, w=150),
        # KU-V-110: tabla de cargas de cimentación, en N, con dos cifras por fila
        span(GA, 7, "(N)", 688, 276, w=7), span(GA, 8, "(N)", 731, 276, w=7),
        span(GA, 9, "EMPTY WEIGHT", 331, 289, w=38), span(GA, 10, "- 440321", 524, 289, w=17), span(GA, 11, "- 440321", 681, 289, w=17),
        span(GA, 12, "EMPTY WEIGHT:", 808, 85, w=40), span(GA, 13, "89800", 860, 85, w=20),
    ]
    out, _ = extraer(spans=spans)
    assert pesos(out, "operating") == [165288.0]
    assert pesos(out, "lifting") == []
    assert pesos(out, "empty") == [89800.0]

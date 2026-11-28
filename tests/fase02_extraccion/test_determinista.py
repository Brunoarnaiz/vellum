"""Extractor determinista: reglas, citas y contrato, con una evidencia sintética pequeña (sin datos reales).

Viene de hack-tc03: ``extract/tests/test_extractor.py`` (las reglas). Los tests del worker (reserva, reintentos,
DEAD_LETTER, interrupciones) van con el orquestador; los de las órdenes y la escritura en extractions, en
test_extraccion.py. Los perfiles salen de las migraciones de supabase/ (los datos iniciales de processing_profiles).
"""

from __future__ import annotations

import pytest

from vellum.core.almacen.esquema import leer_semillas
from vellum.core.contrato.capas import validate_readings
from vellum.core.contrato.capas.lecturas import required_missing
from vellum.fase02_extraccion.determinista import (DeterministicExtractor, _unit_in, design_value, expand_marks,
                                                   parse_rating, parse_size)
from vellum.fase02_extraccion.evidencia import Evidence


def local_profiles() -> dict[str, dict]:
    return {p["profile_id"]: p for p in leer_semillas()["processing_profiles"]}


GA, PAGE, TID = "doc-ga", "doc-ga_p001_v1", "doc-ga_p001_v1_t00"


def bb(x0, y0, x1, y1):
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1}


def span(i, text, x, y, w=20, h=8, decode="NONE", kind="TEXT"):
    return {"span_id": f"{PAGE}_s{i:05d}", "page_id": PAGE, "doc_id": GA, "text": text, "text_raw": text,
            "bbox_pt": bb(x, y, x + w, y + h), "angle_deg": 0.0, "is_visible": True, "decode_method": decode,
            "source": "PDF_TEXT", "token_kind": kind}


def evidence(job, decode="NONE", with_table=True):
    spans = [
        # alzado: «N1» encima de «EL.+1500», «N2  EL.+3200» en la misma fila, TL en EL ±0.00
        span(1, "N1", 100, 92), span(2, "EL.+1500", 100, 108, w=40),
        span(3, "N2", 200, 200), span(4, "EL.+3200", 225, 200, w=40),
        span(5, "T.L.", 100, 290), span(6, "EL.±0.00", 100, 302, w=40),
        span(7, "D.I./I.D. O", 300, 400, w=40), span(8, "1600", 345, 400),
        span(9, "SEMI-ELLIPTICAL HEAD 2:1 INS.ø 1600 THK. MIN. 12", 300, 50, w=150),
        span(10, "SEMI-ELLIPTICAL HEAD 2:1 INS.ø 1600 THK. MIN. 14", 300, 700, w=150),
        span(11, "SKIRT", 300, 750), span(12, "DESIGN PRESSURE", 600, 100, w=70), span(13, "8,5 barg", 700, 100),
        # planta: rótulos cardinales, N1 a 90° con su ángulo escrito
        span(20, "0°", 500, 400), span(21, "90°", 600, 500), span(22, "180°", 500, 600), span(23, "270°", 400, 500),
        span(24, "N1", 625, 515), span(25, "90°", 640, 505),
    ]
    spans = [{**s, "decode_method": decode} if decode != "NONE" else s for s in spans]
    tables = [{"table_id": TID, "page_id": PAGE, "doc_id": GA, "bbox_pt": bb(800, 50, 1100, 120),
               "table_kind_guess": "NOZZLE_SCHEDULE", "method": "FONT_MAP_FIX" if decode != "NONE" else "PDF_TEXT",
               "header": ["MARK", "SIZE", "RATING", "TYPE", "SERVICE"],
               "column_roles": ["MARK", "SIZE", "RATING", "TYPE", "SERVICE"],
               "cells": [["MARK", "SIZE", "RATING", "TYPE", "SERVICE"], ["N1", '6"', "300#", "WN RF", "INLET"],
                         ["N2-3", '2"', "300#", "LWN RF", "LEVEL"]]}] if with_table else []
    page = {"page_id": PAGE, "doc_id": GA, "page_no": 1, "preproc_version": "v1",
            "route": "FONT_MAP_FIX" if decode != "NONE" else "PDF_TEXT", "text_quality": "TEXT_OK"}
    return Evidence(job=job, docs={GA: {"doc_id": GA, "file_name": "GAD_EJ-V-1_rev1.pdf", "rev": 1, "data_alert": decode != "NONE"}},
                    roles={GA: "GA"}, pages=[page], spans=spans, tables=tables)


JOB = {"job_id": "job-1", "tag": "EJ-V-1", "rev": 1, "profile_id": "STATIC_VESSEL", "ga_doc_id": GA,
       "equipment_id": "eq-1", "preproc_version": "v1"}
EQUIP = {"equipment_id": "eq-1", "equipment_class": "VERTICAL_VESSEL"}


def lect(out, entity, key, fld):
    return [r for r in out["readings"] if (r["entity"], r["key"], r["field"]) == (entity, key, fld)]


# ------------------------------------------------------------------ reglas
@pytest.mark.parametrize("txt, esperado", [
    ("N01", ["N1"]), ("L1-6", ["L1", "L2", "L3", "L4", "L5", "L6"]), ("L1-3-5", ["L1", "L3", "L5"]),
    ("SV1÷3", ["SV1", "SV2", "SV3"]), ("N16/N17", ["N16", "N17"]), ("K3B", ["K3B"]), ("NOTA", []),
])
def test_marcas(txt, esperado):
    assert expand_marks(txt) == esperado


def test_tamano_y_rating():
    assert parse_size('12" [DN 300]')[:2] == (12, "in")
    assert parse_size('1 1/2"')[:2] == (1.5, "in")
    assert parse_size("DN 300")[:2] == (300, "DN")
    assert parse_size('4” FOAM INJECTION')[:2] == (4, "in")
    assert parse_rating("#300") == 300 and parse_rating("300#") == 300 and parse_rating("--") is None


def test_lecturas_de_un_ga():
    out, trace = DeterministicExtractor().extract(evidence(JOB), local_profiles()["STATIC_VESSEL"], EQUIP)
    assert validate_readings(out) == []
    assert {r["key"] for r in out["readings"] if r["entity"] == "NOZZLE"} == {"N1", "N2", "N3"}
    size = lect(out, "NOZZLE", "N1", "size")[0]
    assert (size["value"], size["unit"], size["ref_type"], size["ref"], size["row"], size["col"]) == \
        (6.0, "in", "TABLE_CELL", f"{TID}_r01_c01", 1, 1)
    assert lect(out, "NOZZLE", "N3", "rating")[0]["value"] == 300
    e1, e2 = lect(out, "NOZZLE", "N1", "elevation")[0], lect(out, "NOZZLE", "N2", "elevation")[0]
    assert (e1["value"], e1["datum"]) == (1500, "BTL") and e2["value"] == 3200   # apilada y en la misma fila
    o = lect(out, "NOZZLE", "N1", "orientation")[0]
    assert (o["value"], o["datum"], o["ref_type"]) == (90, "NORTE_HORARIO", "SPAN")
    assert not lect(out, "NOZZLE", "N2", "orientation"), "sin ángulo escrito no hay orientación (no se deduce)"
    assert lect(out, "SHELL", "SHELL", "inner_diameter")[0]["value"] == 1600
    assert {(r["key"], r["text"]) for r in out["readings"] if r["entity"] == "HEAD" and r["field"] == "type"} == \
        {("TOP", "ELLIPSOIDAL_2_1"), ("BOTTOM", "ELLIPSOIDAL_2_1")}
    assert lect(out, "HEAD", "TOP", "thickness")[0]["value"] == 12 and lect(out, "HEAD", "BOTTOM", "thickness")[0]["value"] == 14
    dp = lect(out, "DESIGN_DATA", "DESIGN", "design_pressure")[0]
    assert (dp["value"], dp["unit"]) == (8.5, "barg")
    tag = lect(out, "EQUIPMENT", "EQUIPMENT", "tag")[0]
    assert (tag["method"], tag["text"]) == ("FILENAME", "EJ-V-1")
    assert all(not r["data_alert"] for r in out["readings"])


def test_texto_reparado_hereda_data_alert():
    out, _ = DeterministicExtractor().extract(evidence(JOB, decode="FONT_MAP_FIX"), local_profiles()["STATIC_VESSEL"], EQUIP)
    assert validate_readings(out) == []
    leidas = [r for r in out["readings"] if r["method"] != "FILENAME"]
    assert leidas and all(r["method"] == "DECODED_TEXT" and r["data_alert"] for r in leidas)


def test_tabla_de_texto_sin_lineas():
    ev = evidence(JOB, with_table=False)
    ev.spans += [span(40, "NOZZLE", 800, 300, w=30), span(41, "SIZE", 860, 300), span(42, "RATING", 900, 300, w=30),
                 span(43, "DESCRIPTION", 960, 300, w=50),
                 span(44, "N1", 802, 312), span(45, '6"', 860, 312), span(46, "#300", 900, 312), span(47, "Inlet", 960, 312),
                 span(48, "N2", 802, 322), span(49, '3"', 860, 322), span(50, "#150", 900, 322), span(51, "Outlet", 960, 322)]
    out, trace = DeterministicExtractor().extract(ev, local_profiles()["STATIC_VESSEL"], EQUIP)
    assert validate_readings(out) == []
    assert lect(out, "NOZZLE", "N2", "size")[0]["value"] == 3 and lect(out, "NOZZLE", "N2", "rating")[0]["value"] == 150
    assert lect(out, "NOZZLE", "N1", "service")[0]["ref_type"] == "SPAN"
    assert any("sin líneas" in t for t in trace)


def test_geometria_con_rotulo_y_marco_de_planta():
    ev = evidence(JOB)
    ev.spans += [span(70, "12000", 1000, 500, w=25), span(71, "T.T.L TO B.T.L.", 995, 511, w=60),
                 span(72, "EL. -2500", 1000, 650, w=40), span(73, "B.O.B.R.", 1045, 650, w=30),
                 span(74, "D.I./I.D. O", 300, 200, w=40), span(75, "1800", 345, 200)]
    out, _ = DeterministicExtractor().extract(ev, local_profiles()["STATIC_VESSEL"], EQUIP)
    assert validate_readings(out) == []
    assert lect(out, "SHELL", "SHELL", "tangent_length")[0]["value"] == 12000
    assert lect(out, "SUPPORT", "SKIRT", "elevation_base")[0]["value"] == -2500
    # dos diámetros distintos → uno por tramo, de abajo arriba (1600 está más abajo en la página que 1800)
    assert [r["value"] for r in sorted((r for r in out["readings"] if r["entity"] == "SHELL" and r["key"] in ("1", "2")),
                                       key=lambda r: r["key"])] == [1600, 1800]
    plan = [r for r in out["readings"] if r["entity"] == "DRAWING"]
    keys = {r["field"]: r for r in plan}
    assert {"plan_center_x", "plan_center_y", "plan_radius", "plan_zero_angle", "plan_sense"} <= set(keys)
    assert (round(keys["plan_center_x"]["value"]), round(keys["plan_center_y"]["value"])) == (510, 504)
    assert keys["plan_sense"]["text"] == "CW"
    px_ = lect(out, "NOZZLE", "N1", "plan_x")
    assert px_ and px_[0]["unit"] == "pt" and "PLAN-" in px_[0]["note"]
    assert "SUPPORT.height" not in required_missing(out, local_profiles()["STATIC_VESSEL"]["required_fields"])


def test_vista_girada_90():
    """Columna dibujada tumbada: la cota y su número van girados 90° (texto que sube) y la marca está «encima» en el
    sistema del texto, es decir, a su izquierda en la página. Misma regla que en una vista sin girar."""
    ev = evidence(JOB)
    rot = lambda i, t, x, y, w=8, h=30: {**span(i, t, x, y, w=w, h=h), "angle_deg": 90.0}  # noqa: E731
    # «EL. +» (texto que sube) y su número encima en la página (= a la derecha en el sistema del texto); N2 a su izquierda
    ev.spans += [rot(60, "EL. +", 900, 600), rot(61, "4200", 900, 560, h=25), rot(62, "N2", 885, 600, h=12)]
    ev.spans = [s for s in ev.spans if s["span_id"] not in (f"{PAGE}_s00003", f"{PAGE}_s00004")]  # quita la cota sin girar de N2
    out, _ = DeterministicExtractor().extract(ev, local_profiles()["STATIC_VESSEL"], EQUIP)
    assert validate_readings(out) == []
    assert lect(out, "NOZZLE", "N2", "elevation")[0]["value"] == 4200


def test_lista_de_materiales_no_da_boquillas():
    """Una lista de materiales (WEIGHTS) también tiene columna de marca (Pos. / Item) y de designación, pero sus filas
    son chapas y fondos, no boquillas (V05 · ESP. 18 x 3050 x 13094 en GAD_KX-C-0003_rev2)."""
    ev = evidence(JOB)
    ev.tables.append({"table_id": f"{PAGE}_t01", "page_id": PAGE, "doc_id": GA, "bbox_pt": bb(800, 800, 1100, 900),
                      "table_kind_guess": "WEIGHTS", "method": "PDF_TEXT",
                      "header": ["Pos. / Item", "Cant. / Qty.", "Designación / Designation"],
                      "column_roles": ["MARK", "QTY", "SERVICE"],
                      "cells": [["Pos. / Item", "Cant. / Qty.", "Designación / Designation"],
                                ["V05", "1", "ESP. 18 x 3050 x 13094"], ["F01A", "1", "FONDO SEMI-ELIPTICO 2:1"]]})
    out, _ = DeterministicExtractor().extract(ev, local_profiles()["STATIC_VESSEL"], EQUIP)
    assert validate_readings(out) == []
    assert {r["key"] for r in out["readings"] if r["entity"] == "NOZZLE"} == {"N1", "N2", "N3"}


def test_diametro_girado_y_fuera_de_las_tangentes():
    """Columna dibujada tumbada (GAD_KX-C-0001): «I.D. Ø» y su número van girados 90° y el número sigue al rótulo en el
    sentido del texto (encima en la página). La cota del faldón, pasada la T.L., y la cota radial oblicua del anillo
    base de una vista en sección no son el diámetro del cilindro."""
    ev = evidence(JOB)
    # sin los otros diámetros del ejemplo (cota a 1600 y fondos «INS.ø 1600»): aquí solo cuenta la regla nueva
    ev.spans = [s for s in ev.spans if s["span_id"][-6:] not in ("s00007", "s00008", "s00009", "s00010")]
    rot = lambda i, t, x, y, h: {**span(i, t, x, y, w=8, h=h), "angle_deg": 90.0}  # noqa: E731
    ev.spans += [rot(80, "T.L.", 1000, 500, 15), rot(81, "T.L.", 1600, 500, 15),
                 rot(82, "I.D. Ø", 1200, 600, 25), rot(83, "2600", 1200, 570, 25),
                 rot(84, "I.D. Ø 2592", 1700, 560, 45),
                 {**span(85, "I.D.", 1300, 900), "angle_deg": 322.0}, {**span(86, "2246", 1322, 905), "angle_deg": 322.0}]
    out, _ = DeterministicExtractor().extract(ev, local_profiles()["STATIC_VESSEL"], EQUIP)
    assert validate_readings(out) == []
    assert lect(out, "SHELL", "SHELL", "inner_diameter")[0]["value"] == 2600
    assert {r["value"] for r in out["readings"] if r["field"] == "inner_diameter"} == {2600}


def test_diametro_del_equipo_es_la_primera_virola():
    """Dos tramos (1950 arriba, 2600 abajo) en una columna tumbada: las cotas «TO T.L.» crecen hacia la izquierda, así
    que abajo es la derecha y el diámetro del equipo es el de la primera virola desde la TL inferior (2600), aunque
    1950 se acote más veces."""
    ev = evidence(JOB)
    ev.spans = [s for s in ev.spans if s["span_id"][-6:] not in ("s00007", "s00008", "s00009", "s00010")]
    rot = lambda i, t, x, y, h: {**span(i, t, x, y, w=8, h=h), "angle_deg": 90.0}  # noqa: E731
    ev.spans += [rot(80, "T.L.", 300, 500, 15), rot(81, "T.L.", 1600, 500, 15),
                 rot(82, "I.D. Ø", 1400, 600, 25), rot(83, "2600", 1400, 570, 25),
                 rot(84, "I.D. Ø", 500, 600, 25), rot(85, "1950", 500, 570, 25),
                 rot(86, "I.D. Ø", 800, 600, 25), rot(87, "1950", 800, 570, 25),
                 span(88, "+30000 TO T.L.", 350, 700, w=60), span(89, "+10000 TO T.L.", 1000, 700, w=60),
                 span(90, "- 1400 TO T.L.", 1700, 700, w=60)]
    out, _ = DeterministicExtractor().extract(ev, local_profiles()["STATIC_VESSEL"], EQUIP)
    assert validate_readings(out) == []
    main = lect(out, "SHELL", "SHELL", "inner_diameter")[0]
    assert main["value"] == 2600 and "primera virola" in main["note"]
    assert [lect(out, "SHELL", k, "inner_diameter")[0]["value"] for k in ("1", "2")] == [2600, 1950]


def test_tanque_diametro_con_rotulo_detras_y_altura_del_cilindro():
    """Tanque (47T05): el diámetro con el rótulo detrás del número («Ø20000 inside tank») y la altura del cilindro con
    su rótulo («Tank Shell cyl. height 23400»)."""
    ev = evidence(JOB)
    ev.spans = [s for s in ev.spans if s["span_id"][-6:] not in ("s00007", "s00008", "s00009", "s00010")]
    ev.spans += [span(95, "Ø20000 inside tank", 300, 400, w=80), span(96, "Tank Shell cyl. height 23400", 300, 500, w=120)]
    out, _ = DeterministicExtractor().extract(ev, local_profiles()["STATIC_TANK"], {"equipment_id": "eq-1",
                                                                                    "equipment_class": "TANK"})
    assert validate_readings(out) == []
    assert lect(out, "SHELL", "SHELL", "inner_diameter")[0]["value"] == 20000
    assert lect(out, "SHELL", "SHELL", "height")[0]["value"] == 23400


# ------------------------------------------------------------------ valor y unidad de los datos de diseño (det-rules-v7)
@pytest.mark.parametrize("name,text,want", [
    ("design_temperature", "-170/ +60 (7)", 60.0),          # rango: el máximo; «(7)» es llamada a nota
    ("design_temperature", "-10/100", 100.0),
    ("design_temperature", "405 ºC / 309 ºC", 405.0),
    ("design_pressure", "3,5(6, 10)", 3.5),                 # llamada a nota pegada al valor
    ("corrosion_allowance", "(8)", None),                   # solo la llamada a nota: no hay valor
    ("design_temperature", "B2", None),                     # número dentro de un código
    ("operating_pressure", "SA-106", None),
    ("design_pressure", "INT.: 5 kg/cm2 / EXT.: FV", 5.0),  # el «2» de cm2 no es un segundo valor
    ("operating_pressure", "5,8 (5,7)", 5.8),               # decimal entre paréntesis: no es nota ni rango
    ("min_design_temperature", "-20", -20.0),
])
def test_valor_de_dato_de_diseno(name, text, want):
    assert design_value(name, text) == want


@pytest.mark.parametrize("value,label,want", [
    ("-8 mbar / +", "Design pressure min. / max.", "mbar"),   # no «bar»
    ("-20", "MDMT ºC:", "ºC"),                                # la «T» de MDMT no son toneladas
    ("INT.: 5 kg/cm2 / EXT.: FV", "PRESION DE DISEÑO:", "kg/cm2"),  # ni la de INT.
    ("100", "WEIGHT t", "t"),
])
def test_unidad_empieza_en_palabra(value, label, want):
    assert _unit_in(value, label) == want

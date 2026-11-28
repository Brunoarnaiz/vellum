"""Estructura de silver.table_cells que necesita el extractor (petición de la fase 02, 26 nov): líneas de la rejilla
que no se pierden, cabecera debajo de un título, papeles de columna, MARK por contenido, row_key y filas de
continuación."""

from pathlib import Path

import pytest

from vellum.fase01_ingesta.tablas import (Seg, Table, cell_rows, column_role, finish_table, header_levels, refine_roles,
                                         row_mark, table_kind)
from vellum.fase01_ingesta.tablas.rejilla import _xy_cut
from vellum.fase01_ingesta.tablas.segmentos import _merge


def _table(cells, levels, roles, kind="UNKNOWN"):
    return Table((0, 0, 1, 1), cells, levels, [" / ".join(c for c in col[:levels] if c) for col in zip(*cells)],
                 roles, kind, 0, 0.9)


# ---------------------------------------------------------------- líneas de la rejilla

def test_un_trazo_de_otra_zona_no_se_traga_una_linea_de_la_tabla():
    # GAD_KX-C-0003_rev2: el trazo corto (y=1434,96 en x 2281–2323) se comía la línea de tabla de debajo y las
    # filas L7, L8 y P1 quedaban en una.
    out = _merge([Seg(1434.96, 2281.4, 2323.1), Seg(1435.68, 70.8, 990.0), Seg(1434.0, 2099.0, 2140.7)])
    assert any(abs(s.pos - 1435.68) < 0.8 and s.a < 71 and s.b > 989 for s in out)
    assert len(out) == 3
    # Los tramos colineales que se tocan siguen uniéndose
    assert [(s.a, s.b) for s in _merge([Seg(10, 0, 50), Seg(10.3, 50.5, 120)])] == [(0, 120)]


def test_una_linea_colineal_no_pega_dos_tablas_vecinas():
    # Tabla A (x 0–100, 9 filas) y tabla B (x 100–200, 7 filas) con el borde común en x=100; una línea de A sigue
    # colineal con una de B y, al unirse, cruza el borde (GAD_KX-C-0008_rev1).
    hs = [Seg(0, 0, 200), Seg(100, 0, 200)]
    hs += [Seg(y, 0, 100) for y in (10, 20, 30, 40, 50, 70, 80, 90)]
    hs += [Seg(y, 100, 200) for y in (12.5, 25, 37.5, 62.5, 75, 87.5)]
    hs += [Seg(60, 0, 200)]
    vs = [Seg(0, 0, 100), Seg(50, 0, 100), Seg(100, 0, 100), Seg(150, 0, 100), Seg(200, 0, 100)]
    blocks = _xy_cut(hs, vs)
    assert len(blocks) == 2


# ---------------------------------------------------------------- cabecera y papeles

HDM_31V07 = [
    ["", "REV", "", "", "", "", "", "", "", ""],
    ["1", "", "ITEM Nº", "31V07", "", "", "SERVICE", "VENT", "", ""],
    ["2", "", "", "NOZZLES MECHANICAL", "", "", "INFORMATION", "(See Notes)", "", ""],
    ["3", "", "Mark Nº", "Quantity", "Size", "Service", "Rating (V.20, VP.6)", "Facing", "Reinforcing", "Notes"],
    ["4", "", "N1", "1", '24"', "INLET", "150#", "WN", "SRN", "W/ HALF OPEN PIPE"],
    ["5", "", "N2", "1", '24"', "OUTLET", "150#", "WN", "SRN", ""],
    ["6", "", "N3", "1", '3"', "DRAIN", "150#", "WN", "SRN", ""],
    ["7", "01", "N4", "1", '2"', "VENT", "150#", "LWN", "-", ""],
    ["8", "", "", "", "", "", "", "", "", ""],
]


def test_la_cabecera_de_la_hoja_de_datos_va_debajo_del_titulo():
    assert header_levels(HDM_31V07) == 4
    levels = header_levels(HDM_31V07)
    leaf = HDM_31V07[levels - 1]
    t = _table(HDM_31V07, levels, ["UNKNOWN"] * len(leaf))
    # como en detect_tables: primero el nivel más bajo de la cabecera, luego la cabecera entera de la columna
    t.column_roles = [column_role(lf) if column_role(lf) != "UNKNOWN" else column_role(h) for lf, h in zip(leaf, t.header)]
    finish_table(t, None)
    assert t.kind == "NOZZLE_SCHEDULE"
    assert t.column_roles == ["LINE_NO", "REVISION", "MARK", "QTY", "SIZE", "SERVICE", "RATING", "FACING",
                              "REINFORCEMENT", "REMARKS"]
    keys = {r["row_idx"]: r["row_key"] for r in cell_rows(t, None) if r["col_idx"] == 4}
    assert [keys[i] for i in range(4, 9)] == ["N1", "N2", "N3", "N4", None]   # la fila con solo el nº de línea no


def test_una_etiqueta_suelta_de_formulario_no_alarga_la_cabecera():
    cells = [["DESIGN DATA", ""], ["VESSEL", "UNITS"], ["CLIENT", "ACME"], ["DESIGN CODE", "ASME"], ["FLUID", "HC"]]
    assert header_levels(cells) == 1


@pytest.mark.parametrize("header,role", [
    ("Nozzle Type", "TYPE"), ("NOZZLE", "MARK"), ("TUBULADURA / NOZZLE", "MARK"), ("Flange Rating", "RATING"),
    ("Flange", "TYPE"), ("NOZZLE SIZE", "SIZE"), ("OD (mm)", "OD"), ("ESP.REF. REINF. THK.", "REINFORCEMENT"),
    ("ANCHO REF. REINF. WIDTH", "REINFORCEMENT"), ("SCH. Esp./ Thk.", "SCHEDULE"), ("Mark Nº", "MARK"),
    ("NO. OF NOZZLES", "QTY"), ("Standout (to center / T.L.)", "PROJECTION"), ("Rating (Notes V12, V18)", "RATING"),
    ("REV", "REVISION"), ("±FA Kg", "FORCE"), ("FUERZAS kg / FORCES kg / VL", "FORCE"), ("±MT Kg.cm", "MOMENT"),
    # alemán y español del vocabulario del extractor (extract/vocabulario.yaml, header_roles)
    ("Stutzen", "MARK"), ("Kennz.", "MARK"), ("Nennweite", "SIZE"), ("Druckstufe", "RATING"), ("Dichtfläche", "FACING"),
    ("Wandstärke", "SCHEDULE"), ("Länge", "PROJECTION"), ("Bezeichnung", "SERVICE"), ("Höhe", "ELEVATION"),
    ("Winkel", "ORIENTATION"), ("Anzahl", "QTY"), ("Tamaño", "SIZE"), ("Cota", "ELEVATION"), ("Ángulo", "ORIENTATION"),
    ("Conexión", "MARK"), ("Denominación", "SERVICE"), ("Espesor", "SCHEDULE"), ("Height over", "ELEVATION"),
    ("Degrees", "ORIENTATION"),
])
def test_papel_por_cabecera(header, role):
    assert column_role(header) == role


def test_vocabulario_del_extractor_cubierto():
    """Si está el vocabulario del extractor en el repo, cada término de cabecera simple da el mismo papel aquí."""
    fase02 = Path(__file__).resolve().parents[2] / "src" / "vellum" / "fase02_extraccion"
    path = next(iter(sorted(fase02.rglob("vocabulario.yaml"))), None)
    if path is None:
        pytest.skip("el vocabulario del extractor (vocabulario.yaml) llega con la fase 02")
    import re

    import yaml
    roles = yaml.safe_load(path.read_text(encoding="utf-8"))["header_roles"]
    for role, pats in roles.items():
        for p in pats:
            word = re.sub(r"\\\.\??|\[(.)[^\]]*\]|\\w\*|\?", lambda m: m.group(1) or "", p)
            if word.isalpha():
                assert column_role(word) == role, (word, role)


def test_mark_solo_en_la_columna_que_trae_marcas():
    cells = [["Pos.", "Nozzle", "Size"], ["N1", "SRN", '24"'], ["N2", "SRN", '24"'], ["K3A", "NA", ""]]
    t = _table(cells, 1, ["MARK", "MARK", "SIZE"], "NOZZLE_SCHEDULE")
    refine_roles(t)
    assert t.column_roles[0] == "MARK" and t.column_roles[1] != "MARK"


def test_lista_de_boquillas_con_datos_de_diseno_debajo_sigue_teniendo_marcas():
    rows = [["A1", '6"'], ["B1", '6"'], ["D1", '2"'], ["L1-6", '3"'], ["V1", '2"']]
    rows += [[label, "x"] for label in ("DESIGN CODE:", "SPECIAL", "DESIGN", "OPERATING", "TEST", "FLUID", "MDMT",
                                        "CORROSION", "INSULATION", "PWHT")]
    t = _table([["ITEM", "SIZE"]] + rows, 1, ["MARK", "SIZE"], "NOZZLE_SCHEDULE")
    refine_roles(t)
    assert t.column_roles[0] == "MARK"


def test_papel_por_contenido_en_tablas_de_boquillas():
    cells = [["MARK", "", "", "", ""], ["N1", '12"', "300#", "90°", "EL.+1500"], ["N2", '8"', "300#", "180°", "EL.+2500"],
             ["N3", '2"', "150#", "0°", "EL.+800"]]
    t = _table(cells, 1, ["MARK", "UNKNOWN", "UNKNOWN", "UNKNOWN", "UNKNOWN"], "NOZZLE_SCHEDULE")
    refine_roles(t)
    assert t.column_roles == ["MARK", "SIZE", "RATING", "ORIENTATION", "ELEVATION"]
    t2 = _table(cells, 1, ["MARK", "UNKNOWN", "UNKNOWN", "UNKNOWN", "UNKNOWN"], "MATERIALS")
    refine_roles(t2)                       # fuera de las tablas de boquillas no se adivina por contenido
    assert t2.column_roles[1:] == ["UNKNOWN"] * 4


def test_el_tipo_lo_decide_antes_la_cabecera_que_el_texto_de_encima():
    cells = [["DESIGN DATA / DATOS DE DISEÑO", ""], ["DESIGN CODE", "ASME VIII"], ["FLUID", "HC"]]
    t = _table(cells, 1, ["UNKNOWN", "UNKNOWN"])
    assert table_kind(t, "LISTA DE TUBULADURAS / NOZZLE DATA") == "DESIGN_DATA"
    loads = [["TUBULADURA", "TAMAÑO NPS", "RATING LB", "FUERZAS kg", "MOMENTOS kg-m"], ["A1", '12"', "300#", "1335", "-1357,7"]]
    t2 = _table(loads, 1, [column_role(h) for h in loads[0]])
    assert table_kind(t2, None) == "NOZZLE_LOADS"


def test_el_tipo_lo_da_lo_primero_que_dice_la_tabla():
    # GAD_KX-C-0008_rev2, GAD_KW-C-0001_rev2: la tabla de pesos menciona las boquillas en su contenido
    cells = [["WEIGHT & CAPACITY (HOLD)", "", "Shell + Heads + Nozzles + Equipment Supports"],
             ["Fabrication Weight (Kg):", "10852", "Shell + Heads + Nozzles"], ["Empty Weight (Kg):", "31854", "x"]]
    assert table_kind(_table(cells, 1, ["UNKNOWN"] * 3), None) == "WEIGHTS"
    # GAD_KU-V-110: cargas de las silletas, no de boquillas
    saddle = [["FOUNDATION LOADS AT BASE", "", ""], ["Axis", "Fx(Kg)", "Mx(Nm)"], ["X", "1200", "300"]]
    assert table_kind(_table(saddle, 1, ["UNKNOWN", "FORCE", "MOMENT"]), None) == "FOUNDATION_LOADS"
    # una tabla de boquillas sigue siéndolo
    noz = [["NOZZLE", "SIZE", "RATING"], ["N1", '6"', "300#"], ["N2", '2"', "300#"]]
    assert table_kind(_table(noz, 1, ["MARK", "SIZE", "RATING"]), None) == "NOZZLE_SCHEDULE"


def test_marcas_con_letra_antes_que_el_numero_de_linea():
    # HDM_30V07 p2: continuación de la tabla de boquillas cortada aparte, con el nº de línea del formulario delante
    cells = [["9", "N6", "1", '4"', "150#"], ["10", "K1", "1", '4"', "150#"], ["11", "K3A", "1", '4"', "150#"],
             ["12", "K3B", "1", '4"', "150#"]]
    t = _table(cells, 1, ["UNKNOWN", "UNKNOWN", "UNKNOWN", "UNKNOWN", "UNKNOWN"], "NOZZLE_SCHEDULE")
    refine_roles(t)
    assert t.column_roles[1] == "MARK" and t.column_roles[0] != "MARK"


def test_una_columna_con_un_solo_texto_no_es_de_marcas():
    # GAD_KX-C-0008_rev2: «… Nozzles …» en la cabecera da MARK, pero debajo solo hay una nota
    cells = [["Weight", "Shell + Heads + Nozzles"], ["Empty (Kg):", ""], ["", "1.- CANTIDAD DE EQUIPOS: 1 2.- DIMENSIONES"]]
    t = _table(cells, 1, ["UNKNOWN", "MARK"], "NOZZLE_SCHEDULE")
    refine_roles(t)
    assert "MARK" not in t.column_roles
    # una hoja de datos de una sola boquilla sí conserva su columna de marcas
    one = [["Mark Nº", "Size", "Rating"], ["N1", '18"', "150#"]]
    t1 = _table(one, 1, ["MARK", "SIZE", "RATING"], "NOZZLE_SCHEDULE")
    refine_roles(t1)
    assert t1.column_roles[0] == "MARK"


# ---------------------------------------------------------------- filas de continuación

def test_la_fila_que_sigue_sin_marca_lleva_el_row_key_de_la_de_arriba():
    cells = [["MARK", "SIZE", "RATING", "SERVICE", "NOTES"],
             ["N1", '24"', "150#", "INLET WITH HALF", "W/ HALF OPEN"],
             ["", "", "", "OPEN PIPE", "PIPE"],                       # continuación: solo texto
             ["N2", '3"', "150#", "DRAIN", ""],
             ["", '2"', "300#", "", ""],                              # trae valores propios: no es continuación
             ["N3", '2"', "150#", "VENT", ""],
             ["", "", "", "", ""],
             ["", "", "", "STANDPIPE", ""]]                           # tras una fila vacía no se hereda
    t = _table(cells, 1, ["MARK", "SIZE", "RATING", "SERVICE", "REMARKS"], "NOZZLE_SCHEDULE")
    keys = {r["row_idx"]: r["row_key"] for r in cell_rows(t, None) if r["col_idx"] == 3}
    assert keys == {0: None, 1: "N1", 2: "N1", 3: "N2", 4: None, 5: "N3", 6: None, 7: None}


def test_una_subcabecera_dentro_de_la_tabla_no_es_continuacion():
    # GAD_31V07: la subtabla TOEBEHOREN / ACCESSORIES va en la misma rejilla, con sus rótulos bajo columnas de
    # valores (OD, RATING): no sigue a K5. Su fila de cabecera (Pos. · Qty.) tampoco, y «Pos.» no es una marca.
    cells = [["Pos.", "Size", "OD (mm)", "Rating", "Description"], ["K5", '2"', "82.5", "150#", "Temperature"],
             ["", "", "2 1", "TOEBEHOREN", "ACCESSORIES"], ["Pos.", "Qty.", "", "Remarks", "Description"],
             ["X01", "1", "", "", "Name plate"]]
    t = _table(cells, 1, ["MARK", "SIZE", "OD", "RATING", "SERVICE"], "NOZZLE_SCHEDULE")
    keys = {r["row_idx"]: r["row_key"] for r in cell_rows(t, None) if r["col_idx"] == 4}
    assert keys == {0: None, 1: "K5", 2: None, 3: None, 4: "X01"}


def test_formulario_con_cajetin_al_pie_y_rotulo_de_seccion():
    # HDM_KX-C-0003: la columna de nº de línea acaba con el cajetín (DOCUMENT TITLE) y las líneas vacías del
    # formulario no siguen a la última boquilla. GAD_KX-V-0016_rev2: «DESIGN DATA» abre otra sección.
    cells = [["", "Mark Nº", "Size", "Service", "Notes"], ["1", "U1", '3"', "Utility", ""], ["2", "", "", "", ""],
             ["3", "", "", "", ""], ["4", "", "", "DESIGN DATA", ""], ["5", "V1", '2"', "Vent", ""],
             ["6", "", "", "connection", ""], ["DOCUMENT TITLE", "", "", "", ""]]
    t = _table(cells, 1, ["UNKNOWN", "MARK", "SIZE", "SERVICE", "REMARKS"], "NOZZLE_SCHEDULE")
    refine_roles(t)
    assert t.column_roles[0] == "LINE_NO"
    keys = {r["row_idx"]: r["row_key"] for r in cell_rows(t, None) if r["col_idx"] == 3}
    assert keys == {0: None, 1: "U1", 2: None, 3: None, 4: None, 5: "V1", 6: "V1", 7: None}
    assert row_mark("OF") is None and row_mark("B") == "B"

"""Consulta de Datum (``datum.consulta``): sin red, sin LLM. Viene de ``rag/tests/test_rag.py`` de hack-tc03, sin los
tests de vectores, de lecturas del extractor ni del formato de OpenAI; los de ``DatosAlmacen`` son nuevos."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from vellum.core.almacen import AlmacenLocal
from vellum.fase06_revision.datum.consulta import (HERRAMIENTAS, Consultor, DatosAlmacen, DatosMemoria, Version,
                                                   ejecutar, para_anthropic)
from vellum.fase06_revision.datum.consulta.conceptos import CATALOGO, CONCEPTOS, resolver_concepto
from vellum.fase06_revision.datum.consulta.identificadores import (claves_inexistentes, claves_por_numero,
                                                                   detectar_claves, detectar_rev, detectar_tags,
                                                                   normalizar_tag)
from vellum.fase06_revision.datum.consulta.servicios import es_basura, puntuar

AQUI = Path(__file__).parent
TAGS = ["62T02", "80V01", "81V01", "BF-C-0001", "BF-C-0003", "BF-C-0008", "BF-V-0016", "BP-T-710", "BU-V-110",
        "BW-C-0001"]


# ------------------------------------------------------------------ identificadores

def test_tag_tolera_separadores_pero_no_aproxima():
    assert detectar_tags("presión del 80-v-01", TAGS) == ["80V01"]
    assert detectar_tags("datos de bf c 0001 rev 2", TAGS) == ["BF-C-0001"]
    assert detectar_tags("presión de BF-C-1", TAGS) == []
    assert detectar_tags("80V01 frente a 81V01", TAGS) == ["80V01", "81V01"]
    assert normalizar_tag("bf-c-0008", TAGS) == "BF-C-0008"
    assert normalizar_tag("BF-C-8", TAGS) is None


def test_revision():
    assert detectar_rev("80V01 rev 2") == 2
    assert detectar_rev("revisión 1") == 1
    assert detectar_rev("rev2") == 2
    assert detectar_rev("la N3 del 80V01") is None


def test_claves_exactas_e_inexistentes():
    claves = ["N1", "N3", "N3A", "M1", "TOP_HEAD"]
    assert detectar_claves("espesor de la n-3 y de la M 1", claves) == ["N3", "M1"]
    assert detectar_claves("DN150 de la N3A", claves) == ["N3A"]
    assert detectar_claves("BF-C-0001 rev 2", claves) == []
    assert claves_inexistentes("orientación de la N7", claves) == ["N7"]
    assert claves_inexistentes("DN150", claves) == []
    assert claves_por_numero("boquilla 3", claves) == ["N3", "N3A"]


# ------------------------------------------------------------------ conceptos

@pytest.mark.parametrize("pregunta,esperado", [
    ("presión de prueba", {"DESIGN_DATA.test_pressure"}),
    ("¿a qué presión lo prueban?", {"DESIGN_DATA.test_pressure"}),
    ("temperatura mínima de diseño", {"DESIGN_DATA.min_design_temperature"}),
    ("temperatura de diseño", {"DESIGN_DATA.design_temperature"}),
    ("espesor del cuello de la boquilla", {"NOZZLE.neck_thickness"}),
    ("tipo de cara de la brida", {"NOZZLE.facing"}),
    ("peso lleno de agua", {"WEIGHT.test"}),
])
def test_concepto_con_discriminante(pregunta, esperado):
    rc = resolver_concepto(pregunta)
    assert {c.id for c in rc.principal} == esperado and not rc.ambiguo


def test_sin_discriminante_devuelve_el_grupo():
    rc = resolver_concepto("presión del recipiente")
    assert {c.id for c in rc.principal} == {"DESIGN_DATA.design_pressure", "DESIGN_DATA.operating_pressure",
                                            "DESIGN_DATA.test_pressure", "DESIGN_DATA.mawp"}


def test_espesor_sin_elemento_es_ambiguo():
    assert resolver_concepto("espesor").ambiguo


def test_exclusion_no_responde_con_el_interior():
    rc = resolver_concepto("diámetro exterior de la carcasa")
    assert "SHELL.inner_diameter" not in {c.id for c in rc.principal}


def test_catalogo_cubre_los_74_conceptos_medidos():
    medidos = (AQUI / "conceptos_medidos.txt").read_text().split()
    faltan = [m for m in medidos if m not in CATALOGO]
    assert not faltan, faltan
    assert len({c.id for c in CONCEPTOS}) == len(CONCEPTOS)


# ------------------------------------------------------------------ servicios

def test_basura_del_extractor():
    for s in ["ESP. 18 X 3224 X 13094 THK. 18 X 3224 X 13094", "150#", "NEW)",
              "FONDO SEMI-ELIPTICO 2:1 INT.Ø 4150 ESP. MIN. 18", "12"]:
        assert es_basura(s), s
    for s in ["FEED INLET", "MANHOLE", "LEVEL TRANSMITTER", "4” DRAIN", "CO} ROOF RESERVE NOZZLE"]:
        assert not es_basura(s), s


def test_polaridad_entrada_salida():
    assert puntuar("entrada de alimentación", "FEED INLET") > 0
    assert puntuar("entrada", "OVERHEAD VAPOR OUTLET") == -1
    assert puntuar("salida de vapor", "OVERHEAD VAPOR OUTLET") > 0
    assert puntuar("venteo", "DRAIN") == -1
    assert puntuar("boca de hombre", "MANHOLE W/BLIND FLANGE & DAVIT") > 0


def test_buscar_por_servicio_no_confunde_entrada_con_salida(sintetico):
    c = Consultor(sintetico.plano())
    r = c.buscar_boquilla_por_servicio("entrada", "80V01", 2)
    assert {b["entidad"] for b in r["boquillas"]} == {"N1", "N3"}
    r = c.buscar_boquilla_por_servicio("alimentación", "80V01", 2)
    assert r["estado"] == "RESUELTO" and r["boquillas"][0]["entidad"] == "N1"
    assert c.buscar_boquilla_por_servicio("calentador", "80V01", 2)["estado"] == "NO_ENCONTRADO"


# ------------------------------------------------------------------ consultor

def _version_con(sintetico, **cambios) -> DatosMemoria:
    cs = sintetico.campos(2)
    for f in cs:
        if f["field_path"] == "DESIGN_DATA:DESIGN.design_pressure":
            f.update(cambios)
    return DatosMemoria([Version("80V01", 2, "j", "MEMORIA", cs)], TAGS)


def test_avisos_de_un_valor(sintetico):
    r = Consultor(_version_con(sintetico, method="OCR", confidence=0.4, validation_status="CONFLICT",
                               validation_note="GA y HDM no coinciden")).consultar_campo("presión de diseño de 80V01 rev 2")
    av = " | ".join(r["valores"][0]["avisos"])
    assert "OCR" in av and "confianza baja" in av and "CONFLICT" in av
    r = Consultor(_version_con(sintetico, source_ref=None, source_page_id=None, method="DEFAULT_NORMA")).consultar_campo(
        "presión de diseño de 80V01 rev 2")
    assert r["valores"][0]["evidencia"] is None and "inferido" in r["valores"][0]["avisos"][0]


def test_derivado_longitud_entre_tangentes(sintetico):
    r = Consultor(sintetico.plano()).consultar_campo("longitud entre tangentes de 80V01 rev 2")
    assert r["estado"] == "RESUELTO" and r["valores"][0]["origen"] == "DERIVADO"


def test_sin_datos():
    r = Consultor(DatosMemoria([], TAGS)).consultar_campo("presión de diseño de 80V01 rev 2")
    assert r["estado"] == "SIN_DATOS"


def test_dato_que_no_reconoce_pregunta_en_vez_de_adivinar(sintetico):
    """Sin vectores: si el diccionario no reconoce el dato y no hay elemento, se pregunta (nunca se aproxima)."""
    r = Consultor(sintetico.plano()).consultar_campo("¿qué tal el aislamiento del 80V01 rev 2?")
    assert r["estado"] == "AMBIGUO" and r["motivo"] == "No reconozco qué dato pides."


# ------------------------------------------------------------------ herramientas

def test_esquemas_planos():
    a = para_anthropic()
    assert len(a) == len(HERRAMIENTAS)
    for h in a:
        assert set(h) == {"name", "description", "input_schema"}
        assert all(p.get("type") not in ("object", "array") for p in h["input_schema"]["properties"].values())
    json.dumps(a)


def test_despachador_nunca_lanza(sintetico):
    c = Consultor(sintetico.plano())
    assert ejecutar("no_existe", {}, c)["estado"] == "ERROR"
    assert ejecutar("consultar_campo", {}, c)["estado"] == "ERROR"
    r = ejecutar("consultar_campo", {"pregunta": "presión de diseño", "tag": "80-v-01", "rev": "rev2"}, c)
    assert r["estado"] == "RESUELTO" and r["valores"][0]["rev"] == 2
    assert ejecutar("consultar_campo", {"pregunta": "x", "tag": "NOEXISTE"}, c)["estado"] == "ERROR"
    assert ejecutar("listar_conceptos", {"tag": "80V01"}, c)["estado"] == "VARIOS"


def test_concepto_explicito_que_contradice_la_pregunta(sintetico):
    r = ejecutar("consultar_campo", {"pregunta": "presión de prueba de 80V01 rev 2",
                                     "concepto": "DESIGN_DATA.design_pressure"}, Consultor(sintetico.plano()))
    assert r["estado"] == "AMBIGUO"


# ------------------------------------------------------------------ batería

def _clasificar(caso: dict, r: dict) -> str:
    """ACIERTO · CONFUSION (dio un dato que no era: lo único inaceptable) · ABSTENCION · INCOMPLETO · ESTADO."""
    esperados = caso["estado"] if isinstance(caso["estado"], list) else [caso["estado"]]
    debe = any(e in ("RESUELTO", "VARIOS") for e in esperados)
    estado = r.get("estado")
    if estado in ("RESUELTO", "VARIOS"):
        vals = r.get("valores", [])
        conc, ents, revs = ({v[k] for v in vals} for k in ("concepto", "entidad", "rev"))
        if (not debe or (caso.get("tag") and (r.get("interpretacion") or {}).get("tag") != caso["tag"])
                or (caso.get("rev") is not None and revs - {caso["rev"]})
                or (caso.get("conceptos") and conc - set(caso["conceptos"]))
                or (caso.get("entidades") and ents - set(caso["entidades"]))):
            return "CONFUSION"
        if caso.get("conceptos") and conc != set(caso["conceptos"]):
            return "INCOMPLETO"
        return "ACIERTO" if estado in esperados else "ESTADO"
    if debe:
        return "ABSTENCION"
    return "ACIERTO" if estado in esperados else "ESTADO"


def test_bateria_sin_confusiones(sintetico):
    c = Consultor(sintetico.plano())
    casos = [json.loads(linea) for linea in (AQUI / "bateria.jsonl").read_text(encoding="utf-8").splitlines() if linea]
    res = {caso["pregunta"]: _clasificar(caso, c.consultar_campo(caso["pregunta"])) for caso in casos}
    cuenta = Counter(res.values())
    assert cuenta["CONFUSION"] == 0, {p: r for p, r in res.items() if r == "CONFUSION"}
    assert cuenta["ACIERTO"] >= 0.9 * len(casos), cuenta


# ------------------------------------------------------------------ DatosAlmacen (nuevo: era SQL de Databricks)

CAJA = {"x0": 100.0, "y0": 200.0, "x1": 160.0, "y1": 210.0}


@pytest.fixture
def db(tmp_path):
    db = AlmacenLocal(tmp_path / "almacen")
    db.guardar("equipment", [{"equipment_id": "e1", "tag": "80V01"}, {"equipment_id": "e2", "tag": None}],
               "equipment_id")
    db.guardar("documents", [
        {"doc_id": "ga1", "tag": "80V01", "doc_type": "GA", "rev": 1, "data_alert": False, "file_name": "ga1.pdf"},
        {"doc_id": "ga2", "tag": "80V01", "doc_type": "GA", "rev": 2, "data_alert": True, "file_name": "ga2.pdf"},
        {"doc_id": "hdm", "tag": "80V01", "doc_type": "HDM", "rev": None, "data_alert": None, "file_name": "h.pdf"},
        {"doc_id": "ref", "tag": "80V01", "doc_type": "REFERENCE_MODEL", "rev": 2, "file_name": "r.ifc"},
    ], "doc_id")
    campo = {"field_path": "DESIGN_DATA:DESIGN.design_pressure", "entity_type": "DESIGN_DATA",
             "entity_key": "DESIGN", "field_name": "design_pressure", "value_num": 18.0, "unit": "barg",
             "source_doc_id": "ga2", "source_page_id": "ga2_p001", "source_bbox_pt": [1, 2, 3, 4],
             "source_ref": "c-n3-0", "source_ref_type": "TABLE_CELL"}
    db.guardar("extracted_fields", [
        {"json_id": "v1", "source_table": "VALIDATED", "validated_extraction_id": "ve1", "tag": "80V01", "rev": 1,
         "created_at": "2026-11-01T10:00:00+00:00", "fields": [dict(campo, value_num=10.0)]},
        {"json_id": "v2", "source_table": "VALIDATED", "validated_extraction_id": "ve2", "tag": "80V01", "rev": 2,
         "created_at": "2026-11-02T10:00:00+00:00", "fields": [campo]},
        {"json_id": "m2", "source_table": "MODIFIED", "validated_extraction_id": "ve2", "modification_id": "m2",
         "tag": "80V01", "rev": 2, "created_at": "2026-11-03T10:00:00+00:00",
         "fields": [dict(campo, value_num=20.0),
                    dict(campo, field_path="NOZZLE:N3.theta", entity_type="NOZZLE", entity_key="N3",
                         field_name="theta", value_num=90.0, unit="deg")]},
    ], "json_id")
    celda = {"doc_id": "ga2", "page_id": "ga2_p001", "table_id": "t1", "is_header": False}
    db.guardar("table_cells", [
        {**celda, "cell_id": "h-0", "row_idx": 0, "col_idx": 0, "text": "MARK", "is_header": True},
        {**celda, "cell_id": "c-n3-0", "row_idx": 1, "col_idx": 0, "text": "N-3", "header_text": "MARK",
         "bbox_pt": CAJA},
        {**celda, "cell_id": "c-n3-1", "row_idx": 1, "col_idx": 1, "text": "SA-105", "header_text": "MATERIAL",
         "row_key": "N3", "bbox_pt": {"x0": 170.0, "y0": 200.0, "x1": 220.0, "y1": 210.0}},
        {**celda, "cell_id": "c-n1-0", "row_idx": 2, "col_idx": 0, "text": "N1", "header_text": "MARK"},
        {**celda, "cell_id": "c-n1-1", "row_idx": 2, "col_idx": 1, "text": "SA-516 GR.70", "header_text": "MATERIAL",
         "row_key": "N1"},
        {**celda, "table_id": "t0", "cell_id": "c-cero", "row_idx": 0, "col_idx": 0, "text": "N9", "row_key": "N9"},
    ], "cell_id")
    db.guardar("text_spans", [
        {"span_id": "s1", "doc_id": "ga2", "page_id": "ga2_p001", "text": "DESIGN PRESSURE", "bbox_pt": CAJA,
         "decode_method": "PDF_TEXT", "region_id": "r1"},
        {"span_id": "s2", "doc_id": "ga2", "page_id": "ga2_p001", "text": "18 barg",
         "bbox_pt": {"x0": 300.0, "y0": 201.0, "x1": 340.0, "y1": 209.0}},
        {"span_id": "s3", "doc_id": "ga2", "page_id": "ga2_p001", "text": "otra línea",
         "bbox_pt": {"x0": 300.0, "y0": 260.0, "x1": 340.0, "y1": 270.0}},
        {"span_id": "s4", "doc_id": "ga2", "page_id": "ga2_p001", "text": "a la izquierda",
         "bbox_pt": {"x0": 10.0, "y0": 200.0, "x1": 90.0, "y1": 210.0}},
    ], "span_id")
    return db


def test_almacen_version_vigente_por_revision(db):
    d = DatosAlmacen(db)
    assert d.tags() == ["80V01"]
    vs = d.versiones("80V01")
    assert [(v.rev, v.json_id, v.origen, v.modification_id) for v in vs] == [(1, "v1", "VALIDATED", None),
                                                                              (2, "m2", "MODIFIED", "m2")]
    assert vs[1].campos[0]["source_bbox_pt"] == {"x0": 1, "y0": 2, "x1": 3, "y1": 4}
    assert [v.json_id for v in d.versiones("80V01", 1)] == ["v1"] and d.versiones("81V01") == []


def test_almacen_documentos_sin_modelo_de_referencia(db):
    d = DatosAlmacen(db)
    assert [(x["doc_id"], x["data_alert"]) for x in d.documentos("80V01", 2)] == [("ga2", True), ("hdm", False)]
    assert [x["doc_id"] for x in d.documentos("80V01", None)] == ["ga1", "ga2", "hdm"]


def test_almacen_evidencia_de_celda_trae_su_fila_y_de_fragmento_su_region(db):
    d = DatosAlmacen(db)
    ev = d.evidencia("c-n3-1")
    assert ev["tipo"] == "TABLE_CELL" and ev["row_idx"] == 1 and [c["texto"] for c in ev["fila"]] == ["N-3", "SA-105"]
    assert d.evidencia("c-cero")["fila"][0]["texto"] == "N9"          # la fila 0 también (no es «sin fila»)
    s = d.evidencia("s1")
    assert s["tipo"] == "SPAN" and s["region_id"] == "r1" and s["bbox_pt"] == CAJA
    assert d.evidencia("nada") is None


def test_almacen_filas_por_marca_exacta(db):
    d = DatosAlmacen(db)
    filas = d.filas_por_clave(["ga2"], "n3")
    assert [(f["table_id"], f["row_idx"]) for f in filas] == [("t1", 1)]          # por row_key y por la 1.ª columna
    assert [c["texto"] for c in filas[0]["celdas"]] == ["N-3", "SA-105"]
    assert d.filas_por_clave(["ga2"], "N33") == [] and d.filas_por_clave([], "N3") == []


def test_almacen_buscar_celdas_por_texto_cabecera_y_marca(db):
    d = DatosAlmacen(db)
    assert [c["cell_id"] for c in d.buscar_celdas(["ga2"], ["sa-"])] == ["c-n3-1", "c-n1-1"]
    assert [c["cell_id"] for c in d.buscar_celdas(["ga2"], [], ["material"], clave="N1")] == ["c-n1-1"]
    assert [c["cell_id"] for c in d.buscar_celdas(["ga2"], ["mark"])] == ["c-n3-0", "c-n1-0"]   # sin la cabecera
    assert d.buscar_celdas(["ga2"], ["sa-"], limite=1)[0]["cell_id"] == "c-n3-1"


def test_almacen_fragmento_con_lo_que_sigue_en_su_linea(db):
    frag = DatosAlmacen(db).buscar_fragmentos(["ga2"], ["design pressure"])
    assert [(f["span_id"], f["linea"]) for f in frag] == [("s1", "DESIGN PRESSURE 18 barg")]


def test_consultor_sobre_el_almacen_responde_con_la_modificacion_y_busca_en_el_origen(db):
    c = Consultor(DatosAlmacen(db))
    r = c.consultar_campo("presión de diseño de 80V01 rev 2")
    assert r["estado"] == "RESUELTO" and r["valores"][0]["valor"] == 20.0
    assert "alerta de datos" in " ".join(r["valores"][0]["avisos"])
    r = c.consultar_campo("material de la N3 del 80V01 rev 2")
    assert r["estado"] == "NO_ENCONTRADO"
    assert r["evidencia_origen"]["filas"][0]["celdas"][1]["texto"] == "SA-105"
    assert ejecutar("buscar_en_documento", {"tag": "80V01", "rev": 2, "cabecera": "MATERIAL"}, c)["estado"] == "VARIOS"

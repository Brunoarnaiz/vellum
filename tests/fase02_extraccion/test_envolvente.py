"""Medidas de la envolvente que el extractor tiene que leer del plano en vez de dejarlas a la inferencia.

Casos reales de los planos de Técnicas Reunidas (29/11), reproducidos con texto sintético: en todos, el diámetro o el
TL-TL estaban escritos y la inferencia los rellenaba con un valor plausible y falso.
"""

from __future__ import annotations

import pytest

from vellum.core.contrato.capas import validate_readings
from vellum.fase02_extraccion.determinista import DeterministicExtractor
from vellum.fase02_extraccion.evidencia import Evidence

GA, HDM = "doc-ga", "doc-hdm"
PROFILE = {"profile_id": "STATIC_VESSEL", "required_fields": []}


def bb(x0, y0, x1, y1):
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1}


def span(doc, i, text, x, y, w=20, h=8, angle=0.0):
    page = f"{doc}_p001_v1"
    return {"span_id": f"{page}_s{i:05d}", "page_id": page, "doc_id": doc, "text": text, "text_raw": text,
            "bbox_pt": bb(x, y, x + w, y + h), "angle_deg": angle, "is_visible": True, "decode_method": "NONE",
            "source": "PDF_TEXT", "token_kind": "TEXT"}


def extraer(ga_spans, hdm_spans=(), clase="VERTICAL_VESSEL"):
    docs = {GA: {"doc_id": GA, "file_name": "GAD_T-1_rev1.pdf", "rev": 1, "data_alert": False}}
    roles, pages = {GA: "GA"}, [{"page_id": f"{GA}_p001_v1", "doc_id": GA, "page_no": 1, "preproc_version": "v1",
                                 "route": "PDF_TEXT"}]
    if hdm_spans:
        docs[HDM] = {"doc_id": HDM, "file_name": "HDM_T-1.pdf", "rev": None, "data_alert": False}
        roles[HDM] = "HDM"
        pages.append({"page_id": f"{HDM}_p001_v1", "doc_id": HDM, "page_no": 1, "preproc_version": "v1",
                      "route": "PDF_TEXT"})
    job = {"job_id": "job-1", "tag": "T-1", "rev": 1, "profile_id": "STATIC_VESSEL", "ga_doc_id": GA,
           "hdm_doc_id": HDM if hdm_spans else None, "equipment_id": "eq-1", "preproc_version": "v1"}
    ev = Evidence(job=job, docs=docs, roles=roles, pages=pages, spans=list(ga_spans) + list(hdm_spans), tables=[])
    out, _ = DeterministicExtractor().extract(ev, PROFILE, {"equipment_id": "eq-1", "equipment_class": clase})
    assert validate_readings(out) == []
    return out


def valores(out, fld):
    return sorted((r["value"], r.get("unit")) for r in out["readings"]
                  if (r["entity"], r["key"], r["field"]) == ("SHELL", "SHELL", fld))


def test_id_sin_puntos_en_una_cota_girada_y_en_la_llamada_del_fondo():
    """31V07: «ID» suelto y «2950» en vertical; «ID» + «Ø2950 x 13mm MAF» en la llamada del fondo."""
    out = extraer([span(GA, 1, "2950", 300, 100, w=14, h=31, angle=90.0), span(GA, 2, "ID", 300, 142, w=14, h=18, angle=90.0),
                   span(GA, 3, "ID", 500, 40, w=14), span(GA, 4, "Ø2950 x 13mm MAF", 518, 40, w=128)])
    assert {v for v, _ in valores(out, "inner_diameter")} == {2950.0}


def test_id_horizontal_seguido_de_un_numero_no_es_el_diametro():
    """Un «ID» horizontal con un número detrás suele ser una cabecera de tabla: no se lee como diámetro."""
    out = extraer([span(GA, 1, "ID", 100, 100, w=12), span(GA, 2, "1250", 120, 100)])
    assert valores(out, "inner_diameter") == []


@pytest.mark.parametrize("valor, rotulo, esperado", [
    ("29560", "DISTANCE BETWEEN TANGENTS", 29560.0),                                         # KW-C-0001
    ("13580", "DISTANCE FROM T.T.L. TO B.T.L. / DISTANCIA DE T.T.L. A B.T.L.", 13580.0),     # KX-C-0008: rótulo largo
])
def test_rotulos_de_la_cota_entre_tangentes(valor, rotulo, esperado):
    ancho = len(rotulo) * 4                                   # la cifra va centrada sobre su rótulo, como en el plano
    out = extraer([span(GA, 1, valor, 300 + ancho / 2 - 6, 100, w=12), span(GA, 2, rotulo, 300, 110, w=ancho)])
    assert valores(out, "tangent_length") == [(esperado, "mm")]


def test_rotulo_largo_con_cifras_es_una_nota():
    out = extraer([span(GA, 1, "13580", 355, 100, w=12),
                   span(GA, 2, "SEE NOTE 4: DISTANCE FROM T.T.L. TO B.T.L. MEASURED AT 20 C", 300, 110, w=240)])
    assert valores(out, "tangent_length") == []


def test_tl_a_cara_de_brida_no_es_tl_tl():
    """KX-V-0016: «2100 (TL TO F.F)» va de la TL a la cara de la brida de cuerpo; el fondo de arriba empieza después de
    la brida. No es un TL-TL (el valor llega de la hoja de datos, «Length between tangents 2100 mm»)."""
    out = extraer([span(GA, 1, "2100 (TL TO F.F)", 134, 392, w=12, h=70, angle=90.0)])
    assert valores(out, "tangent_length") == []


def test_filas_de_la_hoja_de_datos():
    """KW-C-0001 y KX-V-0016: «Shell ID   2)   1250 mm» y «Length between tangents   2)   29460 mm»."""
    hdm = [span(HDM, 1, "Shell", 90, 266, w=17), span(HDM, 2, "ID", 109, 266, w=7), span(HDM, 3, "2)", 203, 266, w=7),
           span(HDM, 4, "1250", 253, 266, w=16), span(HDM, 5, "mm", 273, 266, w=12),
           span(HDM, 6, "Length", 90, 276, w=23), span(HDM, 7, "between", 115, 276, w=28),
           span(HDM, 8, "tangents", 145, 276, w=29), span(HDM, 9, "2)", 203, 276, w=7),
           span(HDM, 10, "29460", 249, 276, w=20), span(HDM, 11, "mm", 273, 276, w=12),
           span(HDM, 12, "Height", 90, 286, w=22), span(HDM, 13, "of skirt", 114, 286, w=22),
           span(HDM, 14, "11)", 199, 286, w=11), span(HDM, 15, "mm", 273, 286, w=12)]
    out = extraer([span(GA, 1, "SKIRT", 300, 750)], hdm)
    assert valores(out, "inner_diameter") == [(1250.0, "mm")]
    assert valores(out, "tangent_length") == [(29460.0, "mm")]


def test_hoja_de_datos_de_tanque_en_metros():
    """KP-T-710 (API 650): «Tank Diameter *  ID: 20.27  m», «Shell Height*  22  m»; y en el GA «Int. TK #20270»
    (el OCR lee la Ø como «#»)."""
    hdm = [span(HDM, 1, "4.", 66, 207, w=4), span(HDM, 2, "Size Limitations *", 75, 207, w=34),
           span(HDM, 3, "NA", 137, 207, w=7), span(HDM, 4, "Tank Diameter *", 287, 207, w=32),
           span(HDM, 5, "ID: 20.27", 337, 206, w=18), span(HDM, 6, "m", 362, 207, w=5),
           span(HDM, 7, "Shell Height*", 399, 207, w=26), span(HDM, 8, "22", 437, 207, w=5),
           span(HDM, 9, "m", 449, 207, w=5)]
    out = extraer([span(GA, 1, "Int. TK #20270", 1367, 1622, w=67)], hdm, clase="TANK")
    assert valores(out, "inner_diameter") == [(20.27, "m"), (20270.0, "mm")]
    assert valores(out, "height") == [(22.0, "m")]


def test_diametro_de_tanque_sin_id_no_es_interior():
    hdm = [span(HDM, 1, "Tank Diameter", 287, 207, w=32), span(HDM, 2, "20.3", 337, 207, w=12),
           span(HDM, 3, "m", 352, 207, w=5)]
    out = extraer([span(GA, 1, "ROOF", 100, 100)], hdm, clase="TANK")
    assert valores(out, "inner_diameter") == []


def test_valor_sin_unidad_no_se_lee():
    hdm = [span(HDM, 1, "Shell", 90, 266, w=17), span(HDM, 2, "ID", 109, 266, w=7), span(HDM, 3, "1250", 253, 266, w=16)]
    out = extraer([span(GA, 1, "SKIRT", 300, 750)], hdm)
    assert valores(out, "inner_diameter") == []

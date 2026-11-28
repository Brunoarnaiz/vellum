"""Paso 2 (clasificar y enrutar) y arreglos de la revisión del preprocesado. Sin almacén ni LLM."""

from datetime import datetime, timezone

from vellum.fase01_ingesta import clasificacion as C
from vellum.fase01_ingesta.clasificacion import reglas
from vellum.fase01_ingesta.nombres import equipment_id_for
from vellum.fase01_ingesta.preprocesado.documento import process_document
from vellum.fase01_ingesta.tablas import reading_order
from vellum.fase01_ingesta.preprocesado.texto import numeric_and_unit

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
PROFILES = [
    {"profile_id": "STATIC_VESSEL", "match_family": "STATIC",
     "match_classes": ["VERTICAL_VESSEL", "HORIZONTAL_VESSEL", "COLUMN"], "is_fallback": False, "active": True},
    {"profile_id": "STATIC_TANK", "match_family": "STATIC", "match_classes": ["TANK"], "is_fallback": False,
     "active": True},
    {"profile_id": "GENERIC", "match_family": None, "match_classes": [], "is_fallback": True, "active": True},
]


def ev(tag, doc_type, texts, name=None, folder="vessels/SET-A"):
    doc_id = f"{tag}-{doc_type}"
    d = {"doc_id": doc_id, "tag": tag, "file_name": name or f"{doc_type}_{tag}.pdf", "file_ext": "pdf",
         "doc_type_hint": doc_type, "naming_pattern": "STANDARD", "source_folder": f"{folder}/{tag}", "rev": 1,
         "is_latest": True}
    e = C.DocEvidence(d, pages=[{"page_id": doc_id + "_p001", "doc_id": doc_id, "page_no": 1,
                                 "page_type": "GA_FULL_SHEET" if doc_type == "GA" else "DS_DESIGN"}])
    e.lines = [C.Line(doc_id, doc_id + "_p001", t, (0, 0, 10, 10), "mm" if t.endswith("mm") else None) for t in texts]
    return e


def labels(props):
    return {lab: C.decide_label([p for p in props if p.label == lab]) for lab in C.EQUIPMENT_LABELS}


# ---------------------------------------------------------------- reglas

def test_columna_con_platos_y_faldon_aunque_la_hdm_cite_sillas_y_patas():
    evs = [ev("BW-C-0001", "GA", ["TRAY #01", "TRAY #02", "SKIRT", "ANILLO FALDON", "ASME VIII DIV 1", "300#", "3200 mm"]),
           ev("BW-C-0001", "DATASHEET", ["MECHANICAL DATASHEET FOR SOUR WATER STRIPPER", "Saddle & Base Plate:",
                                         "Leg & Base Plate:", "PER SADDLE", "Transport Saddles"])]
    d = labels(C.rules_equipment("BW-C-0001", evs))
    assert d["EQUIPMENT_CLASS"].value == "COLUMN" and d["EQUIPMENT_CLASS"].confidence >= 0.9
    assert d["SUPPORT_TYPE"].value == "SKIRT" and d["SUPPORT_TYPE"].agree
    assert d["FAMILY"].value == "STATIC"
    assert d["DESIGN_CODE"].value == "ASME_VIII"
    assert d["UNIT_SYSTEM"].value == "MIXED"          # mm + bridas ASME


def test_tanque_api650_patas_del_techo_no_son_soporte():
    evs = [ev("BP-T-710", "DATASHEET", ["API 650", "BIONAPHTHA PRODUCT STORAGE TANK", "Landing Legs",
                                        "Field Adjustable Legs?", "ANNULAR PLATE", "Column Lateral Load"])]
    d = labels(C.rules_equipment("BP-T-710", evs))
    assert d["EQUIPMENT_CLASS"].value == "TANK"
    assert d["SUPPORT_TYPE"].value == "FLAT_BOTTOM_ANCHORED"
    assert d["DESIGN_CODE"].value == "API_650"


def test_ko_drum_con_sillas_es_horizontal_aunque_cite_otra_columna():
    evs = [ev("80V01", "GA", ["(HORIZONTAL VESSEL)", "FIXED SADDLE", "SLIDING SADDLE"]),
           ev("80V01", "DATASHEET", ["MECHANICAL DATASHEET FOR MAINTENANCE FLARE K.O. DRUM",
                                     "maximum foundation bearing pressure, being the column resting",
                                     "feed from Fractionator"])]
    d = labels(C.rules_equipment("80V01", evs))
    assert d["EQUIPMENT_CLASS"].value == "HORIZONTAL_VESSEL"
    assert d["SUPPORT_TYPE"].value == "SADDLES"


def test_recipiente_vertical_sobre_patas_con_nota_que_enumera_soportes():
    evs = [ev("BF-V-0016", "GA", ['DETAIL "LEGS"', "SUPPORT LEGS FOR VERTICAL VESSELS", "(SADDLES, LEGS, BRACKETS)"]),
           ev("BF-V-0016", "DATASHEET", ["MECHANICAL DATASHEET FOR FUEL GAS K.O. DRUM", "Fractionator reboiler"])]
    d = labels(C.rules_equipment("BF-V-0016", evs))
    assert d["EQUIPMENT_CLASS"].value == "VERTICAL_VESSEL"
    assert d["SUPPORT_TYPE"].value == "LEGS"


def test_tag_contenido_parecido_y_ausente():
    assert reglas._tag_proposal(ev("62T02", "GA", ["Design date tank 62T02"]), "62T02", "e").evidence_text.startswith("CONTENT")
    assert reglas._tag_proposal(ev("62T02", "DATASHEET", ["(tank T60T02)"]), "62T02", "e").evidence_text.startswith("MISMATCH")
    assert reglas._tag_proposal(ev("80V01", "GA", ["SADDLE"]), "80V01", "e").evidence_text.startswith("FILENAME")


# ---------------------------------------------------------------- decisión

def test_fuentes_que_coinciden_dan_auto_ok_y_las_que_discrepan_revision():
    evs = [ev("BF-C-0008", "GA", ["ABSORBER", "TRAY #1", "TRAY #2", "SKIRT", "FALDON"])]
    props = C.rules_equipment("BF-C-0008", evs)
    res = C.decide_equipment("BF-C-0008", props, PROFILES, None, NOW, llm_ok=True)
    assert res.equipment["classification_status"] == "AUTO_OK"
    assert res.equipment["profile_id"] == "STATIC_VESSEL" and res.equipment["review_reason"] is None
    assert res.equipment["label_version"] == 1
    llm = C.Proposal("EQUIPMENT", "EQUIPMENT_CLASS", "HORIZONTAL_VESSEL", "LLM", 0.8, equipment_id_for("BF-C-0008"))
    res = C.decide_equipment("BF-C-0008", props + [llm], PROFILES, None, NOW, llm_ok=True)
    assert res.equipment["classification_status"] == "NEEDS_REVIEW"
    assert res.equipment["signals_agree"] is False
    assert "HORIZONTAL_VESSEL" in res.equipment["review_reason"]


def test_perfil_de_reserva_va_a_revision():
    props = [C.Proposal("EQUIPMENT", "FAMILY", "ROTATING", "TEXT_RULES", 0.95, "e"),
             C.Proposal("EQUIPMENT", "EQUIPMENT_CLASS", "PUMP", "TEXT_RULES", 0.95, "e")]
    res = C.decide_equipment("P-1", props, PROFILES, None, NOW, llm_ok=True)
    assert res.equipment["profile_id"] == "GENERIC"
    assert res.equipment["classification_status"] == "NEEDS_REVIEW"


def test_lo_revisado_por_una_persona_no_lo_cambia_la_reclasificacion():
    prev = {"equipment_id": "e", "tag": "X", "family": "STATIC", "equipment_class": "COLUMN", "support_type": "SKIRT",
            "unit_system": "MIXED", "design_code": "ASME_VIII", "flange_standard": "ASME_B16_5",
            "profile_id": "STATIC_VESSEL", "classification_status": "CONFIRMED", "label_version": 2,
            "labels_confidence": 1.0, "signals_agree": True}
    props = [C.Proposal("EQUIPMENT", "EQUIPMENT_CLASS", "TANK", "TEXT_RULES", 0.95, "e"),
             C.Proposal("EQUIPMENT", "FAMILY", "STATIC", "TEXT_RULES", 0.95, "e")]
    res = C.decide_equipment("X", props, PROFILES, prev, NOW, llm_ok=True)
    assert not res.changed and res.equipment["equipment_class"] == "COLUMN"
    assert all(not p.is_applied for p in props)
    assert any("revisado por una persona" in n for n in res.notes)


def test_cambio_de_etiquetas_sube_la_version():
    evs = [ev("T", "GA", ["API 650", "STORAGE TANK", "ANNULAR PLATE"])]
    props = C.rules_equipment("T", evs)
    prev = {"equipment_id": equipment_id_for("T"), "tag": "T", "family": "STATIC", "equipment_class": "COLUMN",
            "support_type": "SKIRT", "unit_system": "UNKNOWN", "design_code": "UNKNOWN", "flange_standard": "UNKNOWN",
            "profile_id": "STATIC_VESSEL", "classification_status": "AUTO_OK", "label_version": 3,
            "created_at": NOW, "classified_at": NOW}
    res = C.decide_equipment("T", props, PROFILES, prev, NOW, llm_ok=False)
    assert res.changed and res.equipment["label_version"] == 4 and res.equipment["profile_id"] == "STATIC_TANK"


def test_revision_humana_corrige_y_recalcula_perfil():
    prev = {"equipment_id": "e", "tag": "X", "family": "STATIC", "equipment_class": "VERTICAL_VESSEL",
            "support_type": "LEGS", "unit_system": "MIXED", "design_code": "ASME_VIII", "flange_standard": "ASME_B16_5",
            "profile_id": "STATIC_VESSEL", "classification_status": "NEEDS_REVIEW", "label_version": 1}
    eq, props, changed = C.apply_review(prev, {"equipment_class": "tank", "SUPPORT_TYPE": "FLAT_BOTTOM_ANCHORED"},
                                        "ana", "es un tanque", PROFILES, NOW)
    assert eq["classification_status"] == "OVERRIDDEN" and eq["profile_id"] == "STATIC_TANK"
    assert eq["label_version"] == 2 and eq["classified_by"] == "ana"
    assert set(changed) == {"EQUIPMENT_CLASS", "SUPPORT_TYPE"}
    assert all(p.source == "HUMAN" and p.is_applied for p in props)
    eq, props, changed = C.apply_review(prev, {}, "ana", None, PROFILES, NOW)
    assert eq["classification_status"] == "CONFIRMED" and not changed and eq["label_version"] == 1
    try:
        C.apply_review(prev, {"EQUIPMENT_CLASS": "BARCO"}, "ana", None, PROFILES, NOW)
        raise AssertionError("debería rechazar un valor fuera del vocabulario")
    except ValueError:
        pass


def test_respuesta_del_llm_plana_o_anidada_y_cita_inventada():
    data = {"equipment_class": "COLUMN", "equipment_class_confidence": 0.99, "equipment_class_evidence": "TRAY #01",
            "support_type": {"value": "SKIRT", "confidence": 0.9, "evidence": "texto que no existe"},
            "family": "STATIC", "family_confidence": 0.9, "family_evidence": "VISUAL: carcasa"}
    e = ev("BF-C-0001", "GA", ["TRAY #01", "SKIRT"])
    llm = C.LlmClassifier.__new__(C.LlmClassifier)
    llm.model_name = "claude-haiku-5-5"
    props = {p.label: p for p in llm.to_proposals("BF-C-0001", [e], data, C.build_digest("BF-C-0001", [e]), False)}
    assert props["EQUIPMENT_CLASS"].confidence == C.LLM_CONF_CAP          # recortada a 0,85
    assert props["EQUIPMENT_CLASS"].evidence_page_id == e.pages[0]["page_id"]
    assert props["SUPPORT_TYPE"].confidence <= C.LLM_UNVERIFIED_CAP       # la cita no está en la evidencia
    assert props["FAMILY"].confidence <= C.LLM_UNVERIFIED_CAP             # «VISUAL» sin imagen


def test_ids_de_propuesta_estables():
    a = C.Proposal("EQUIPMENT", "FAMILY", "STATIC", "TAG", 0.55, "e", evidence_text="x")
    b = C.Proposal("EQUIPMENT", "FAMILY", "STATIC", "TAG", 0.55, "e", evidence_text="x")
    assert a.classification_id == b.classification_id
    row = a.row(NOW)
    assert row["evidence_bbox_pt"] is None and row["created_at"] == NOW


# ---------------------------------------------------------------- arreglos de la revisión del paso 1b

def test_fraccion_imposible_no_tumba_el_documento():
    assert numeric_and_unit('1/0"', "NPS", None) == (None, '"')
    assert numeric_and_unit('2 1/0"', "NPS", None)[0] is None
    assert numeric_and_unit("5'-6 1/0\"", "DIMENSION", None) == (None, None)
    assert numeric_and_unit('2 1/2"', "NPS", None)[0] == 2.5


def test_orden_de_lectura_del_texto_girado():
    # «EL. + 5750» escrito de abajo arriba (90°): EL. abajo, 5750 arriba
    words = [{"text": "5750", "bbox": (10, 0, 20, 30), "angle": 90.0},
             {"text": "+", "bbox": (10, 35, 20, 40), "angle": 90.0},
             {"text": "EL.", "bbox": (10, 45, 20, 60), "angle": 90.0}]
    assert " ".join(words[k]["text"] for k in reading_order([0, 1, 2], words)) == "EL. + 5750"
    flat = [{"text": "B", "bbox": (20, 0, 30, 10), "angle": 0.0}, {"text": "A", "bbox": (0, 0, 10, 10), "angle": 0.0}]
    assert [flat[k]["text"] for k in reading_order([0, 1], flat)] == ["A", "B"]


def test_documento_que_falla_no_deja_filas_a_medias(tmp_path):
    bad = tmp_path / "roto.pdf"
    bad.write_bytes(b"%PDF-1.4 esto no es un pdf")
    r = process_document({"doc_id": "d", "tag": "X", "rev": 1, "doc_type_hint": "GA"}, str(bad), str(tmp_path),
                         "v1", with_tiles=False, ocr_engine="none")
    assert r.error and r.doc_update["ingest_status"] == "FAILED"
    assert not (r.pages or r.regions or r.tiles or r.spans or r.tables or r.cells or r.images)
    assert set(r.doc_update) == {"doc_id", "ingest_status", "ingest_error"}


def test_pendiente_de_clasificar_no_depende_de_equipment_id():
    # el registro ya rellena equipment_id por el TAG: lo que marca «sin clasificar» es doc_type
    from vellum.fase01_ingesta.cli import unclassified
    base = {"tag": "X-1", "doc_type": None, "file_ext": "pdf", "ingest_status": "PREPROCESSED"}
    assert unclassified(base) and unclassified({**base, "equipment_id": "e"})
    assert not unclassified({**base, "doc_type": "GA"}) and not unclassified({**base, "tag": None})
    assert not unclassified({**base, "ingest_status": "UPLOADED"})
    assert unclassified({**base, "file_ext": "ifc", "ingest_status": "UPLOADED"})

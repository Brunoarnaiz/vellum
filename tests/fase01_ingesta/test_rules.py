"""Tests sin conexión de las reglas de la fase 01 (nombres, texto, tablas, rejilla de recortes, registro)."""

from datetime import datetime, timezone
from pathlib import Path

import pytest

from vellum.fase01_ingesta import config
from vellum.fase01_ingesta.nombres import doc_id_for, parse_name
from vellum.fase01_ingesta.preprocesado.paginas import paper_size, text_quality, tile_grid
from vellum.fase01_ingesta.registro import build_registration
from vellum.fase01_ingesta.tablas import Table, column_role, header_levels, table_kind
from vellum.fase01_ingesta.preprocesado.texto import (garbled_ratio, is_garbled_word, languages_of, number_format_of, numeric_and_unit,
                             parse_number, token_kind)


def test_nombres():
    n = parse_name("GAD_KX-C-0001_rev2.pdf")
    assert (n.tag, n.doc_type_hint, n.rev, n.naming_pattern) == ("KX-C-0001", "GA", 2, "STANDARD")
    assert parse_name("HDM_KP-T-710_rev1.pdf").rev == 1
    assert parse_name("HDM_47T05.pdf").rev is None
    assert parse_name("VESOR_30V07.pdf").doc_type_hint == "ORIENTATION"
    assert parse_name("KX-C-0003.ifc").doc_type_hint == "REFERENCE_MODEL"
    m = parse_name("COMPRESOR-GA2-Rev0.pdf")
    assert (m.tag, m.rev, m.naming_pattern, m.doc_type_hint) == ("COMPRESOR-GA2", 0, "LEGACY", "GA")
    assert parse_name("LEEME.txt").doc_type_hint == "OTHER"
    assert doc_id_for("/a/b.pdf") == doc_id_for("/a/b.pdf") != doc_id_for("/a/c.pdf")


def test_legibilidad():
    assert is_garbled_word("E^/KE^")
    assert is_garbled_word("ϭϮϯ")
    assert is_garbled_word("\x03EǑ")
    assert is_garbled_word("���")
    assert not is_garbled_word("----")
    assert not is_garbled_word("CORROSION")
    assert not is_garbled_word("Ø300x10mm")
    assert garbled_ratio(["NOZZLE SCHEDULE", "E^/KE^ ϭϮϯ"])[0] == 0.5


def test_tipo_de_fragmento_y_numeros():
    assert token_kind("HOLD") == "PLACEHOLDER"
    assert token_kind('12"') == "NPS"
    assert token_kind("DN100") == "DN"
    assert token_kind("300#") == "RATING"
    assert token_kind("45°") == "ANGLE"
    assert token_kind("EL. +12500") == "ELEVATION"
    assert token_kind("N2A") == "NOZZLE_MARK"
    assert token_kind("M24") == "TEXT"
    assert token_kind("3200") == "DIMENSION"
    assert token_kind("SHELL") == "TEXT"
    assert parse_number("1.600", "DECIMAL_COMMA", "DIMENSION") == 1600
    assert parse_number("1,5", "DECIMAL_COMMA") == 1.5
    assert parse_number("1.5", "DECIMAL_POINT") == 1.5
    assert numeric_and_unit('2-1/2"', "NPS", None) == (2.5, '"')
    assert numeric_and_unit("344'-6\"", "DIMENSION", None)[1] == "ft-in"


def test_documento():
    assert number_format_of(["1,5 2,25 3,1"]) == "DECIMAL_COMMA"
    assert number_format_of(["1.5 2.25 3.1"]) == "DECIMAL_POINT"
    assert "ES" in languages_of(["PRESIÓN DE DISEÑO", "TEMPERATURA", "PESO", "NOTAS"])
    assert "EN" in languages_of(["DESIGN PRESSURE", "TEMPERATURE", "WEIGHT"])


def test_tablas():
    assert column_role("NOZZLE MARK") == "MARK"
    assert column_role("MARCA ITEM") == "MARK"
    assert column_role("TAMAÑO SIZE [DN]") == "SIZE"
    assert column_role("CLASE RATING") == "RATING"
    assert column_role("PROYEC. STANDOUT") == "PROJECTION"
    assert column_role("ORIENT. DEGREES") == "ORIENTATION"
    cells = [["ITEM", "QUANT.", "SIZE", "RATING"], ["A1", "1", '6"', "300#"], ["B1", "2", '4"', "150#"]]
    assert header_levels(cells) == 1
    t = Table((0, 0, 1, 1), cells, 1, cells[0], [column_role(h) for h in cells[0]], "UNKNOWN", 0, 0.9)
    assert table_kind(t, None) == "NOZZLE_SCHEDULE"
    t2 = Table((0, 0, 1, 1), [], 1, ["TP", "X (mm)", "Y (mm)", "Z (mm)"], ["MARK", "X", "Y", "Z"], "UNKNOWN", 0, 0.9)
    assert table_kind(t2, None) == "TERMINAL_POINTS"
    t3 = Table((0, 0, 1, 1), [], 1, ["MARK", "ORIENT."], ["MARK", "ORIENTATION"], "UNKNOWN", 0, 0.9)
    assert table_kind(t3, "ORIENTACIONES DE COSTURAS") == "WELD_ORIENTATION"


def test_paginas_y_recortes():
    assert paper_size(2384, 1684) == "A1"
    assert paper_size(612, 792) == "LETTER"
    assert text_quality(5000, 0.3, 0, 0, 0, 0, 0.05)[0] == "TEXT_GARBLED"
    assert text_quality(300, 0, 0, 5000, 0.96, 0, 0.06) == ("TEXT_OUTLINED", "OCR")
    assert text_quality(0, 0, 0.6, 0, 1, 0.6, 0.04)[0] == "RASTER_ONLY"
    assert text_quality(5000, 0, 0.1, 3000, 0.05, 0.1, 0.05)[0] == "MIXED"
    assert text_quality(5000, 0, 0, 3000, 0.05, 0, 0.05) == ("TEXT_OK", "PDF_TEXT")
    W, H = 3370.0, 2384.0
    grid = tile_grid(W, H)
    max_pt = config.TILE_MAX_PX * 72 / config.TILE_DPI
    assert all(b[2] - b[0] <= max_pt + 0.01 and b[3] - b[1] <= max_pt + 0.01 for _, _, b in grid)
    assert min(b[0] for *_, b in grid) == 0 and abs(max(b[2] for *_, b in grid) - W) < 0.01
    assert abs(max(b[3] for *_, b in grid) - H) < 0.01


def test_registro_duplicados_y_revisiones(tmp_path):
    files = []
    for rel, content in [("datos_reto/vessels/SET-A/X-1/GAD_X-1_rev1.pdf", b"a"), ("datos_reto/vessels/SET-A/X-1/GAD_X-1_rev2.pdf", b"b"),
                         ("datos_reto/mechanical/GAD_X-1_rev1.pdf", b"a")]:
        p = tmp_path / rel.replace("/", "_")
        p.write_bytes(content)
        files.append((rel, p, len(content)))
    reg = build_registration(files, [], "system", datetime(2026, 11, 26, tzinfo=timezone.utc))
    by = {Path(r["storage_path"]).parent.name + "/" + r["file_name"]: r for r in reg.documents}
    assert by["mechanical/GAD_X-1_rev1.pdf"]["ingest_status"] == "DUPLICATE"
    assert by["X-1/GAD_X-1_rev1.pdf"]["ingest_status"] == "UPLOADED"
    assert by["X-1/GAD_X-1_rev2.pdf"]["is_latest"] is True
    assert by["X-1/GAD_X-1_rev1.pdf"]["is_latest"] is False
    assert by["X-1/GAD_X-1_rev2.pdf"]["supersedes_doc_id"] == by["X-1/GAD_X-1_rev1.pdf"]["doc_id"]
    assert {r["source_area"] for r in reg.documents} == {"DATOS_RETO"}
    assert by["X-1/GAD_X-1_rev1.pdf"]["source_folder"] == "vessels/SET-A/X-1"


def test_registro_familia_de_revisiones(tmp_path):
    """Todas las revisiones de un plano comparten doc_family_id y las posteriores apuntan al original."""
    now = datetime(2026, 11, 26, tzinfo=timezone.utc)

    def files_for(items):
        out = []
        for rel, content in items:
            p = tmp_path / rel.replace("/", "_")
            p.write_bytes(content)
            out.append((rel, p, len(content)))
        return out

    first = files_for([("datos_reto/vessels/X-1/GAD_X-1_rev1.pdf", b"a"), ("datos_reto/vessels/X-1/GAD_X-1_rev2.pdf", b"b"),
                       ("datos_reto/vessels/X-1/HDM_X-1.pdf", b"c"), ("datos_reto/vessels/Y-2/GAD_Y-2_rev1.pdf", b"d"),
                       ("datos_reto/vessels/suelto.pdf", b"e")])
    reg = build_registration(first, [], "system", now)
    by = {r["file_name"]: r for r in reg.documents}
    r1, r2, hdm, y, loose = (by[n] for n in ["GAD_X-1_rev1.pdf", "GAD_X-1_rev2.pdf", "HDM_X-1.pdf", "GAD_Y-2_rev1.pdf", "suelto.pdf"])
    assert r1["doc_family_id"] == r2["doc_family_id"]
    assert len({r1["doc_family_id"], hdm["doc_family_id"], y["doc_family_id"], loose["doc_family_id"]}) == 4
    assert r1["revision_of_doc_id"] is None and r2["revision_of_doc_id"] == r1["doc_id"]
    assert hdm["revision_of_doc_id"] is None and loose["revision_of_doc_id"] is None

    assert r1["lineage_source"] == "NAME" and loose["lineage_source"] is None

    # Filas ya registradas sin las columnas nuevas (antes de la 0107 y la 0109): el registro las rellena
    cols = ["doc_id", "storage_path", "content_sha256", "tag", "doc_type_hint", "rev", "ingest_status", "is_latest",
            "supersedes_doc_id", "doc_family_id", "revision_of_doc_id", "lineage_source", "source_area", "file_name",
            "equipment_id"]

    def stored(r, **over):   # como lo devuelve el SQL: todo texto
        return dict({k: (str(r[k]).lower() if isinstance(r[k], (bool, int)) else r[k]) for k in cols}, **over)
    old = [stored(r, doc_family_id=None, revision_of_doc_id=None, lineage_source=None) for r in reg.documents]
    back = build_registration(first, old, "system", now)
    assert back.new == 0 and back.lineage_updates == 5
    fixed = {u["doc_id"]: u for u in back.documents}
    assert fixed[r2["doc_id"]] == {"doc_id": r2["doc_id"], "is_latest": True, "supersedes_doc_id": r1["doc_id"],
                                   "doc_family_id": r1["doc_family_id"], "revision_of_doc_id": r1["doc_id"],
                                   "lineage_source": "NAME"}
    done = [stored(r) for r in reg.documents]
    assert build_registration(first, done, "system", now).documents == []

    # Lo subido fuera de «añadir revisión» no se liga por el nombre: es un plano propio
    up = build_registration(first + files_for([("uploads/GAD_X-1_rev3.pdf", b"f")]), done, "ana", now)
    assert len(up.documents) == 1
    r3 = up.documents[0]
    assert r3["doc_family_id"] != r1["doc_family_id"] and r3["revision_of_doc_id"] is None
    assert r3["is_latest"] is True and r3["lineage_source"] is None


def _docs(tmp_path):
    files = []
    for rel, content in [("datos_reto/vessels/X-1/GAD_X-1_rev1.pdf", b"a"), ("datos_reto/vessels/X-1/GAD_X-1_rev2.pdf", b"b"),
                         ("datos_reto/vessels/X-1/HDM_X-1.pdf", b"c"), ("datos_reto/mechanical/BOMBA-GA1-Rev1.pdf", b"d"),
                         ("datos_reto/mechanical/BOMBA-GA9-Rev2.pdf", b"e")]:
        p = tmp_path / rel.replace("/", "_")
        p.write_bytes(content)
        files.append((rel, p, len(content)))
    reg = build_registration(files, [], "system", datetime(2026, 11, 26, tzinfo=timezone.utc))
    return files, reg.documents


def test_anadir_revision_desde_un_plano(tmp_path):
    """Botón «añadir revisión»: el plano lo da el botón y el número sale de las revisiones que ya tiene."""
    from vellum.fase01_ingesta.revisiones import RevisionError, plan_revision
    _, rows = _docs(tmp_path)
    by = {r["file_name"]: r for r in rows}
    r1, r2, hdm = by["GAD_X-1_rev1.pdf"], by["GAD_X-1_rev2.pdf"], by["HDM_X-1.pdf"]

    # Plano con revisiones: la siguiente a la mayor, se entre por la que se entre; el nombre del fichero no decide
    new, changed, family = plan_revision(rows, r1["doc_id"], "plano_del_proveedor_FINAL.pdf", "sha-x", 10, 1, "ana")
    assert (new["rev"], new["rev_label"], new["lineage_source"]) == (3, "rev3", "DASHBOARD")
    assert new["doc_family_id"] == r1["doc_family_id"] and new["revision_of_doc_id"] == r1["doc_id"]
    assert new["supersedes_doc_id"] == r2["doc_id"] and new["is_latest"] is True
    assert (new["tag"], new["doc_type_hint"], new["source_area"], new["uploaded_by"]) == ("X-1", "GA", "UPLOAD", "ana")
    assert [c["doc_id"] for c in changed] == [r2["doc_id"]] and changed[0]["is_latest"] is False
    assert [f["doc_id"] for f in family] == [r1["doc_id"], r2["doc_id"], new["doc_id"]]

    # Plano sin revisiones y sin número (la HDM): la primera revisión es la 1
    r2.update(changed[0])
    rows.append(new)
    rev_hdm, changed, _ = plan_revision(rows, "HDM_X-1.pdf", "HDM_nueva.pdf", "sha-y", 10, 1, "ana")
    assert rev_hdm["rev"] == 1 and rev_hdm["revision_of_doc_id"] == hdm["doc_id"] and rev_hdm["doc_type_hint"] == "DATASHEET"
    assert [c["doc_id"] for c in changed] == [hdm["doc_id"]]

    with pytest.raises(RevisionError, match="formato"):
        plan_revision(rows, r1["doc_id"], "modelo.ifc", "sha-ifc", 10, None, "ana")

    # El registro posterior respeta lo que entró por el dashboard
    with pytest.raises(RevisionError, match="ya está registrado"):
        plan_revision(rows, r1["doc_id"], "otra_copia.pdf", "sha-x", 10, 1, "ana")
    hdm.update(changed[0])
    rows.append(rev_hdm)
    assert build_registration([], rows, "system").documents == []


def test_enlace_a_mano(tmp_path):
    """datos_reto: el enlace lo fijamos nosotros; el registro no lo deshace."""
    from vellum.fase01_ingesta.revisiones import RevisionError, plan_link
    _, rows = _docs(tmp_path)
    by = {r["file_name"]: r for r in rows}
    b1, b2, r1, r2 = by["BOMBA-GA1-Rev1.pdf"], by["BOMBA-GA9-Rev2.pdf"], by["GAD_X-1_rev1.pdf"], by["GAD_X-1_rev2.pdf"]
    assert b1["doc_family_id"] != b2["doc_family_id"]   # por el nombre son equipos distintos

    doc, changes = plan_link(rows, "BOMBA-GA9-Rev2.pdf", "BOMBA-GA1-Rev1.pdf")
    assert {c["doc_id"] for c in changes} == {b1["doc_id"], b2["doc_id"]}
    ch = {c["doc_id"]: c for c in changes}
    assert ch[b2["doc_id"]] == {"doc_id": b2["doc_id"], "is_latest": True, "supersedes_doc_id": b1["doc_id"],
                                "revision_of_doc_id": b1["doc_id"], "doc_family_id": b1["doc_family_id"],
                                "lineage_source": "MANUAL", "rev": 2}
    assert ch[b1["doc_id"]]["is_latest"] is False and ch[b1["doc_id"]]["lineage_source"] == "NAME"
    for r in rows:
        r.update(ch.get(r["doc_id"], {}))
    assert build_registration([], rows, "system").documents == []   # el registro no lo pisa

    # Dos revisiones con el mismo número no caben en un plano; con --rev sí
    with pytest.raises(RevisionError, match="ya tiene una revisión 2"):
        plan_link(rows, r2["doc_id"], b1["doc_id"])
    doc, changes = plan_link(rows, r2["doc_id"], b1["doc_id"], rev=3)
    ch = {c["doc_id"]: c for c in changes}
    assert ch[r2["doc_id"]]["rev"] == 3 and ch[r2["doc_id"]]["supersedes_doc_id"] == b2["doc_id"]
    assert ch[r1["doc_id"]]["is_latest"] is True       # su plano se queda con una sola emisión
    for r in rows:
        r.update(ch.get(r["doc_id"], {}))

    # Desligar: vuelve a ser un plano propio y sigue siendo decisión manual
    doc, changes = plan_link(rows, r2["doc_id"], None)
    ch = {c["doc_id"]: c for c in changes}
    assert ch[r2["doc_id"]]["revision_of_doc_id"] is None and ch[r2["doc_id"]]["lineage_source"] == "MANUAL"
    assert ch[r2["doc_id"]]["doc_family_id"] not in {r1["doc_family_id"], b1["doc_family_id"]}
    assert ch[b2["doc_id"]]["is_latest"] is True
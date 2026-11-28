"""La CLI de la fase 01 de punta a punta con PDF sintéticos: subida, registro, preprocesado, clasificación, revisión
humana, revisiones de un plano y borrado. Con el almacén local y, si hay VELLUM_TEST_DATABASE_URL, con Postgres
(claves foráneas de verdad)."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from vellum.fase01_ingesta import cli


def pdf(path: Path, lines: list[str]) -> Path:
    d = pymupdf.open()
    page = d.new_page(width=842, height=595)
    for i, text in enumerate(lines):
        page.insert_text((50, 60 + 22 * i), text, fontsize=12)
    path.parent.mkdir(parents=True, exist_ok=True)
    d.save(path)
    d.close()
    return path


GA = ["GENERAL ARRANGEMENT FOR VERTICAL VESSEL T-1", "SKIRT SUPPORT", "DESIGN CODE: ASME VIII DIV. 1",
      "FLANGES ASME B16.5", "NOZZLE N1 2\" 150# RF"]


@pytest.fixture
def run(almacen, tmp_path, monkeypatch):
    monkeypatch.setenv("VELLUM_OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("VELLUM_USUARIO", "ana")
    return lambda *args: cli.main([str(a) for a in args], db=almacen)


def test_flujo_completo(run, almacen, tmp_path, capsys):
    reto = tmp_path / "reto"
    first = pdf(reto / "vessels" / "T-1" / "GAD_T-1_rev1.pdf", GA)
    pdf(reto / "vessels" / "T-1" / "GAD_T-1_rev2.pdf", GA + ["REV 2"])
    (reto / "vessels" / "T-1" / "copia").mkdir()
    (reto / "vessels" / "T-1" / "copia" / "GAD_T-1_rev1.pdf").write_bytes(first.read_bytes())   # duplicado
    (reto / "LEEME.txt").write_text("notas")

    # ---- subida y registro
    assert run("upload", reto) == 0
    assert run("upload", reto) == 0 and "0 ficheros para subir" in capsys.readouterr().out
    assert {k for k, _ in almacen.listar("documents")} >= {"datos_reto/vessels/T-1/GAD_T-1_rev1.pdf", "datos_reto/LEEME.txt"}
    assert run("register") == 0
    docs = {d["storage_path"]: d for d in almacen.leer("documents")}
    r1, r2 = docs["datos_reto/vessels/T-1/GAD_T-1_rev1.pdf"], docs["datos_reto/vessels/T-1/GAD_T-1_rev2.pdf"]
    dup = docs["datos_reto/vessels/T-1/copia/GAD_T-1_rev1.pdf"]
    assert dup["ingest_status"] == "DUPLICATE" and r1["ingest_status"] == "UPLOADED"
    assert r2["is_latest"] is True and r2["supersedes_doc_id"] == r1["doc_id"] and r2["revision_of_doc_id"] == r1["doc_id"]
    assert docs["datos_reto/LEEME.txt"]["tag"] is None
    assert [e["tag"] for e in almacen.leer("equipment")] == ["T-1"]   # el equipo nace con su primer documento
    assert run("register") == 0 and "0 nuevos" in capsys.readouterr().out

    # ---- preprocesado (y reprocesado: sustituye, no duplica)
    assert run("preprocess", "--ocr", "none", "--no-tiles", "--workers", 1) == 0
    pages = almacen.leer("pages")
    assert len(pages) == 2 and almacen.contar("text_spans") > 0
    assert almacen.bajar("pages", pages[0]["overview_path"]).stat().st_size > 0
    assert {d["ingest_status"] for d in almacen.leer("documents", igual={"tag": "T-1"})} == {"PREPROCESSED", "DUPLICATE"}
    n_spans, n_regions = almacen.contar("text_spans"), almacen.contar("page_regions")
    assert run("preprocess", "--reprocess", "--tag", "t-1", "--ocr", "none", "--no-tiles", "--workers", 1) == 0
    assert (almacen.contar("text_spans"), almacen.contar("page_regions"), almacen.contar("pages")) == (n_spans, n_regions, 2)

    # ---- clasificación por reglas
    assert run("classify") == 0
    eq = almacen.leer("equipment")[0]
    assert eq["classification_status"] in ("AUTO_OK", "NEEDS_REVIEW") and eq["label_version"] == 1
    assert eq["profile_id"] is not None and almacen.contar("classifications") > 0
    assert {d["doc_type"] for d in almacen.leer("documents", en={"doc_id": [r1["doc_id"], r2["doc_id"]]})} == {"GA"}
    assert run("classify") == 0 and "No hay equipos" in capsys.readouterr().out

    # ---- revisión humana: manda sobre la reclasificación automática
    assert run("review", "--tag", "T-1", "--set", "EQUIPMENT_CLASS=COLUMN", "--note", "es una columna") == 0
    eq = almacen.leer("equipment")[0]
    assert (eq["classification_status"], eq["equipment_class"], eq["classified_by"]) == ("OVERRIDDEN", "COLUMN", "ana")
    assert run("classify", "--all") == 0
    assert almacen.leer("equipment")[0]["equipment_class"] == "COLUMN"
    human = almacen.leer("classifications", igual={"source": "HUMAN", "label": "EQUIPMENT_CLASS"})
    assert [(h["value"], h["is_applied"]) for h in human] == [("COLUMN", True)]

    # ---- revisión nueva de un plano, enlace a mano y planos
    rev3 = pdf(tmp_path / "subida" / "plano_proveedor.pdf", GA + ["REV 3"])
    assert run("add-revision", "--of", "GAD_T-1_rev1.pdf", rev3) == 0
    new = almacen.leer("documents", igual={"file_name": "plano_proveedor.pdf"})[0]
    assert (new["rev"], new["is_latest"], new["lineage_source"], new["uploaded_by"]) == (3, True, "DASHBOARD", "ana")
    assert new["storage_path"].startswith("uploads/planos/") and almacen.bajar("documents", new["storage_path"])
    assert almacen.leer("documents", ["is_latest"], igual={"doc_id": r2["doc_id"]}) == [{"is_latest": False}]
    assert run("add-revision", "--of", "GAD_T-1_rev1.pdf", rev3) == 1                  # el mismo fichero otra vez
    assert run("link", "--doc", "plano_proveedor.pdf", "--unlink") == 0
    assert almacen.leer("documents", ["is_latest"], igual={"doc_id": r2["doc_id"]}) == [{"is_latest": True}]
    assert run("planos", "--tag", "T-1", "--only-revised") == 0
    assert "GAD_T-1_rev2.pdf" in capsys.readouterr().out

    # ---- borrar un documento que otro sustituye y volver a registrarlo
    assert run("reset", "--doc", r1["doc_id"]) == 2                                  # sin --yes no borra
    assert run("reset", "--doc", r1["doc_id"], "--yes") == 0
    assert not almacen.leer("documents", igual={"doc_id": r1["doc_id"]})
    assert not almacen.leer("pages", igual={"doc_id": r1["doc_id"]})
    assert run("register") == 0
    back = {d["doc_id"]: d for d in almacen.leer("documents", igual={"tag": "T-1"})}
    assert back[r2["doc_id"]]["supersedes_doc_id"] == r1["doc_id"] and back[r2["doc_id"]]["rev"] == 2
    assert back[r1["doc_id"]]["ingest_status"] == "UPLOADED"

    # ---- estado y borrado total
    assert run("status") == 0
    out = capsys.readouterr().out
    assert "T-1" in out and "OVERRIDDEN" in out
    assert run("reset", "--all", "--yes") == 0
    assert all(almacen.contar(t) == 0 for t in ("documents", "equipment", "pages", "text_spans", "classifications",
                                                "plan_acl"))
    assert almacen.listar("pages") == [] and almacen.listar("documents") != []      # los originales se quedan


def test_sin_motor_de_ocr_no_preprocesa(run, almacen, tmp_path, monkeypatch):
    pdf(tmp_path / "r" / "GAD_X-1_rev1.pdf", GA)
    run("upload", tmp_path / "r")
    run("register")
    from vellum.fase01_ingesta.preprocesado import ocr
    monkeypatch.setattr(ocr, "make_engine", lambda name="auto": None)
    assert run("preprocess", "--ocr", "tesseract") == 2
    assert almacen.contar("pages") == 0


def test_simulaciones_no_escriben(run, almacen, tmp_path):
    pdf(tmp_path / "r" / "GAD_X-1_rev1.pdf", GA)
    assert run("upload", tmp_path / "r", "--dry-run") == 0 and almacen.listar("documents") == []
    run("upload", tmp_path / "r")
    assert run("register", "--dry-run") == 0 and almacen.contar("documents") == 0
    run("register")
    assert run("preprocess", "--ocr", "none", "--no-tiles", "--workers", 1, "--dry-run") == 0
    assert almacen.contar("pages") == 0
    assert list((tmp_path / "out").rglob("pages.json"))

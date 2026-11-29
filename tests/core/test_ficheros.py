"""CLI de ficheros (``python -m vellum ficheros``): las fases sobre JSON e IFC en disco, sin almacén.

Sobre los ejemplos ficticios del contrato (``contracts/ejemplos``) y las muestras sintéticas (``core/contrato/muestras``).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("ifctester")         # G09 (extra validacion)
pytest.importorskip("ifcdiff")           # IFC↔IFC del delta (extra delta)

from vellum.core.cli import main as vellum  # noqa: E402
from vellum.core.orquestador.ficheros import compilar_ficheros  # noqa: E402
from vellum.core.orquestador.ficheros.cli import comprobar_backtest, esquemas  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
EJEMPLOS = RAIZ / "contracts" / "ejemplos"
REV1 = EJEMPLOS / "EJ-V-0001_rev1.modelo.json"
TS = "2026-11-29T00:00:00"


@pytest.fixture(scope="module")
def rev2(tmp_path_factory) -> Path:
    """La rev 2 de EJ-V-0001: la rev 1 con 2 mm más de espesor de envolvente."""
    d = json.loads(REV1.read_text(encoding="utf-8"))
    d["equipment"]["rev"], d["equipment"]["rev_label"] = 2, "rev2"
    d["components"][0]["params"]["thickness"]["v"] += 2
    p = tmp_path_factory.mktemp("rev2") / "EJ-V-0001_rev2.modelo.json"
    p.write_text(json.dumps(d), encoding="utf-8")
    return p


@pytest.fixture(scope="module")
def compilado(tmp_path_factory):
    return compilar_ficheros(REV1, tmp_path_factory.mktemp("rev1"), timestamp=TS)


def test_el_grupo_esta_en_la_cli(capsys):
    assert vellum([]) == 0                   # sin grupo: la ayuda con todos
    assert "ficheros" in capsys.readouterr().out


def test_compilar_valida_el_ifc_y_deja_el_resumen(compilado):
    assert compilado.estado == "VALIDATED" and compilado.validacion_ok
    assert compilado.controles["G08"].startswith("PASS") and compilado.controles["G10"].startswith("PASS")
    assert compilado.controles["G11"].startswith("SKIPPED_REFERENCE_UNAVAILABLE")      # sin --ref
    resumen = json.loads((compilado.carpeta / "resumen.json").read_text(encoding="utf-8"))
    assert resumen["artifact_id"] == compilado.artifact_id and compilado.ifc.exists()
    assert "G09" in (compilado.carpeta / "validacion.md").read_text(encoding="utf-8")


def test_compilar_es_determinista(compilado, tmp_path):
    otra = compilar_ficheros(REV1, tmp_path, timestamp=TS)
    assert otra.artifact_id == compilado.artifact_id
    assert otra.ifc.read_bytes() == compilado.ifc.read_bytes()


def test_compilar_con_anterior_escribe_cambios_y_delta(compilado, rev2, tmp_path):
    p = compilar_ficheros(rev2, tmp_path, anterior=REV1, ifc_anterior=compilado.ifc, referencia=compilado.ifc,
                          timestamp=TS)
    assert p.ifc_cambios is not None and p.ifc_cambios.exists()
    assert p.controles["G11"].startswith("PASS")
    diff = json.loads(Path(p.informes["delta/revision_diff.json"]).read_text(encoding="utf-8"))
    assert [c["field"] for c in diff["changes"]] == ["thickness"]
    assert Path(p.informes["delta/changes.bcf"]).exists()


def test_cli_compilar(rev2, tmp_path, capsys):
    rc = vellum(["ficheros", "compilar", str(rev2), "--anterior", str(REV1), "--out", str(tmp_path), "--json"])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["estado"] == "VALIDATED"


def test_validate_inspect_compare_y_faults(compilado, capsys):
    ifc = str(compilado.ifc)
    assert vellum(["ficheros", "validate", ifc]) == 0
    assert vellum(["ficheros", "inspect", ifc, str(REV1)]) == 0
    assert vellum(["ficheros", "compare", ifc, ifc]) == 0
    assert "100.0/100" in capsys.readouterr().out
    assert vellum(["ficheros", "faults", str(REV1), "--json"]) == 0      # sin bloqueantes
    assert json.loads(capsys.readouterr().out)["tag"] == "EJ-V-0001"


def test_ifc_e_ifc_contrato(tmp_path, capsys):
    assert vellum(["ficheros", "ifc", str(REV1), "--out", str(tmp_path / "x.ifc")]) == 0
    assert (tmp_path / "x.ifc").exists()
    assert vellum(["ficheros", "ifc-contrato", *map(str, sorted(EJEMPLOS.glob("*.modelo.json"))),
                   "--out", str(tmp_path / "contrato")]) == 0
    assert (tmp_path / "contrato" / "EJ-K-0001" / "rev0.ifc").exists()
    assert "MAL" not in capsys.readouterr().out


def test_samples(tmp_path, capsys):
    assert vellum(["ficheros", "samples", "--out", str(tmp_path)]) == 0
    assert len(list(tmp_path.glob("*.ifc"))) == len(list(tmp_path.glob("*.validacion.md"))) >= 5
    assert "CON ERRORES" not in capsys.readouterr().out


def test_resolve_escribe_el_definitivo_y_las_filas(tmp_path, capsys):
    rc = vellum(["ficheros", "resolve", str(EJEMPLOS / "EJ-V-0001_rev1.lecturas.json"), "--out",
                 str(tmp_path / "b.json"), "--rows", str(tmp_path / "filas"), "--as-of", "2026-11-29T00:00:00Z"])
    assert rc == 0
    b = json.loads((tmp_path / "b.json").read_text(encoding="utf-8"))
    assert b["schema"].startswith("ga2model.model/") and b["equipment"]["tag"] == "EJ-V-0001"
    v = json.loads((tmp_path / "filas" / "validated_extractions.json").read_text(encoding="utf-8"))
    assert v["json_sha256"] and v["tag"] == "EJ-V-0001"


def test_infer_reglas_y_priors(tmp_path, capsys):
    assert vellum(["ficheros", "infer", str(REV1), "--out", str(tmp_path / "c.json")]) == 0
    assert (tmp_path / "c.json").exists()
    assert vellum(["ficheros", "infer-rules"]) == 0
    assert "| Regla |" in capsys.readouterr().out
    assert vellum(["ficheros", "samples", "--out", str(tmp_path / "m")]) == 0
    assert vellum(["ficheros", "infer-fit", *map(str, sorted((tmp_path / "m").glob("*.json"))),
                   "--out", str(tmp_path / "empresa.yaml")]) == 0


def test_los_esquemas_de_contracts_estan_al_dia():
    """contracts/esquemas sale del código: si cambia un modelo, `python -m vellum ficheros schemas` lo regenera."""
    carpeta = RAIZ / "contracts" / "esquemas"
    for nombre, esquema in esquemas().items():
        en_git = json.loads((carpeta / nombre).read_text(encoding="utf-8"))
        assert en_git == esquema, f"{nombre} desfasado: python -m vellum ficheros schemas"


def test_backtest_no_empeora_frente_a_la_linea_base():
    """La puerta de regresión de la capa de inferencia (infer-backtest --check)."""
    from vellum.core.contrato.muestras import all_samples
    from vellum.fase03_inferencia.reglas import backtest as B

    base = json.loads((RAIZ / "bench" / "inferencia_linea_base.json").read_text(encoding="utf-8"))
    assert comprobar_backtest(B.run(all_samples()), base) == []


def test_comprobar_backtest_detecta_lo_que_empeora():
    base = {"coverage": 0.5, "accuracy": 0.9, "by_grade": {"A": {"accuracy": 1.0}, "D": {"accuracy": 0.3}}}
    res = {"coverage": 0.5, "accuracy": 0.8, "by_grade": {"A": {"accuracy": 1.0}, "D": {"accuracy": 0.2}}}
    assert comprobar_backtest(res, base) == ["accuracy", "grado D"]

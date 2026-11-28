"""``python -m vellum revision diff|summary`` con EquipmentModel y con el JSON definitivo del contrato (capa B).

Viene de hack-tc03: los comandos ``diff`` y ``summary`` de ``ga2model/cli.py`` (``ifcdiff`` lo prueba
``test_ifc_completo.py``).
"""
import copy
import json

from vellum.core.contrato import esquema as S
from vellum.core.contrato import muestras as samples
from vellum.core.cli import main as vellum_main
from vellum.fase06_revision.cli import main


def test_diff_y_summary_de_dos_equipmentmodel(tmp_path, capsys):
    a, b = samples.vertical_vessel(), samples.vertical_vessel()
    b.rev = "B"
    b.nozzle("N3").elevation = S.length(4400)
    (tmp_path / "a.json").write_text(a.model_dump_json())
    (tmp_path / "b.json").write_text(b.model_dump_json())
    assert main(["diff", str(tmp_path / "a.json"), str(tmp_path / "b.json")]) == 0
    assert "N3 se desplaza +200 mm en elevación" in capsys.readouterr().out
    assert main(["diff", str(tmp_path / "a.json"), str(tmp_path / "b.json"), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["changes"]
    assert main(["summary", str(tmp_path / "a.json"), str(tmp_path / "b.json"), "--pdf", str(tmp_path / "r.pdf")]) == 0
    assert "ESTIMACIÓN" in capsys.readouterr().out and (tmp_path / "r.pdf").exists()


def test_diff_de_la_capa_b_y_el_grupo_en_la_cli_de_vellum(tmp_path, capsys, ejemplo):
    m1 = ejemplo("EJ-V-0001_rev1.modelo")
    m2 = copy.deepcopy(m1)
    m2["equipment"]["rev"] = 2
    m2["attributes"]["design"]["design_pressure"]["v"] = 15.0
    (tmp_path / "r1.modelo.json").write_text(json.dumps(m1))
    (tmp_path / "r2.modelo.json").write_text(json.dumps(m2))
    assert vellum_main(["revision", "diff", str(tmp_path / "r1.modelo.json"), str(tmp_path / "r2.modelo.json"),
                        "--json"]) == 0
    cambios = json.loads(capsys.readouterr().out)
    assert cambios["changes"] or cambios["pending"]

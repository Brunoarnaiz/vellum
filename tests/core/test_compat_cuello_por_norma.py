"""El cuello derivado por norma (ASME B36.10M) sigue al NPS final del canónico (core/contrato/capas/compat.py)."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from vellum.core.contrato.capas.compat import to_equipment_model

EJ = Path(__file__).resolve().parents[2] / "contracts" / "ejemplos" / "EJ-V-0001_rev1.modelo.json"


def _modelo_con_n1(nps: float, cuello: float, regla: str = "STD.ASME_B36_10M@2018") -> dict:
    d = copy.deepcopy(json.loads(EJ.read_text(encoding="utf-8")))
    n1 = next(c for c in d["components"] if c["id"] == "NOZZLE:N1")
    n1["params"]["nps"] = {"v": nps, "b": "RECONCILED", "rule": "JUDGE.PICK_CANDIDATE@1", "src": ["r:018"], "conf": 0.8}
    n1["params"]["neck_outer_diameter"] = {"v": cuello, "b": "STANDARD", "src": ["NOZZLE:N1.nps"], "rule": regla,
                                           "conf": 0.97}
    return d


def _cuello(d: dict) -> float:
    em = to_equipment_model(d)
    return next(n for n in em.nozzles if n.mark.value == "N1").neck_outside_diameter.value


def test_cuello_por_norma_se_recalcula_si_el_juez_cambia_el_nps():
    # 62T02: el juez dejó NPS 12 y el cuello seguía siendo el de 42" (1067 mm)
    assert _cuello(_modelo_con_n1(12.0, 1067.0)) == 323.8
    assert _cuello(_modelo_con_n1(10.0, 1016.0)) == 273.0


def test_cuello_por_norma_que_ya_casa_o_leido_no_se_toca():
    assert _cuello(_modelo_con_n1(8.0, 219.1)) == 219.1
    # un cuello leído del plano (otra regla) manda sobre la tabla
    assert _cuello(_modelo_con_n1(12.0, 330.0, regla="READ.TABLE@1")) == 330.0

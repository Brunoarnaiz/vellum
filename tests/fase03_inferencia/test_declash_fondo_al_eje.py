"""El repaso de choques (resolve.em_to_b._declash) prueba el eje del fondo cuando no queda radio libre fuera de él."""
from __future__ import annotations

from vellum.fase03_inferencia.resolutor.em_to_b import _declash


class _B:
    def __init__(self):
        self.issues: list[tuple] = []

    def _issue(self, *a, **k):
        self.issues.append(a)


def _p(v, **kw):
    return {"v": v, **kw}


def _comps() -> list[dict]:
    # KX-V-0016 rev1: fondo superior de 800 mm; B1 (6") apartada del eje por su orientación deducida y el venteo V1
    # cerca, en la misma orientación: las caras se solapan
    return [
        {"id": "SHELL:1", "type": "SHELL", "params": {"s0": _p(0.0), "s1": _p(2150.0), "inner_diameter": _p(800.0)}},
        {"id": "HEAD:TOP", "type": "HEAD", "params": {"inner_diameter": _p(800.0), "depth": _p(200.0)}},
        {"id": "NOZZLE:B1", "type": "NOZZLE", "mount": "AXIAL", "host": "HEAD:TOP", "params": {
            "face_s": _p(2579.0, b="READ"), "flange_outer_diameter": _p(317.5),
            "r": _p(141.2, b="INFERRED", grade="D", rule="NOZ.AXIAL_OFF_AXIS_BY_ORIENTATION@1", src=["r:1"]),
            "theta": _p(185.0, b="INFERRED", grade="C", rule="GEO.THETA_FROM_PLAN_POSITION@1", src=["r:2"])}},
        {"id": "NOZZLE:V1", "type": "NOZZLE", "mount": "AXIAL", "host": "HEAD:TOP", "params": {
            "face_s": _p(2760.0, b="DERIVED"), "flange_outer_diameter": _p(152.4),
            "r": _p(223.8, b="INFERRED", grade="D", rule="NOZ.AXIAL_OFF_AXIS_BY_ORIENTATION@1", src=["r:3"]),
            "theta": _p(180.0, b="READ")}},
    ]


def test_boquilla_de_fondo_que_choca_sin_radio_libre_va_al_eje():
    comps, b = _comps(), _B()
    _declash(comps, b)
    b1 = next(c for c in comps if c["id"] == "NOZZLE:B1")["params"]
    v1 = next(c for c in comps if c["id"] == "NOZZLE:V1")["params"]
    assert b1["r"]["v"] == 0.0 and b1["r"]["rule"] == "NOZ.NUDGE_NO_CLASH@1"
    assert v1["r"]["v"] == 223.8 and v1["theta"]["v"] == 180.0   # lo leído no se toca
    assert any("B1" in str(i) and "V1" in str(i) for i in b.issues)   # y queda el aviso

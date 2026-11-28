"""Materiales: tensión admisible (ASME II-D, aprox.) y densidad.

Solo para validadores de plausibilidad (espesor mínimo por presión, peso de
acero). No sustituye al cálculo mecánico. Valores en MPa.
"""
from __future__ import annotations

import re

_TEMPS = [40, 100, 150, 200, 250, 300, 350, 400, 450]
_S: dict[str, list[float]] = {
    "SA-516-70": [138, 138, 138, 138, 138, 138, 134, 117, 82],
    "SA-516-60": [118, 118, 118, 118, 118, 118, 114, 101, 74],
    "SA-515-70": [138, 138, 138, 138, 138, 138, 134, 117, 82],
    "SA-285-C": [108, 108, 108, 108, 108, 108, 106, 95, 70],
    "SA-106-B": [118, 118, 118, 118, 118, 118, 114, 101, 74],
    "SA-105": [138, 138, 138, 138, 138, 138, 134, 117, 82],
    "SA-240-304": [138, 115, 103, 96, 90, 85, 82, 79, 77],
    "SA-240-304L": [115, 115, 103, 96, 90, 85, 82, 79, 77],
    "SA-240-316": [138, 117, 106, 98, 92, 87, 84, 82, 80],
    "SA-240-316L": [115, 115, 103, 96, 90, 85, 82, 79, 77],
    "SA-387-11-2": [138, 138, 138, 138, 138, 138, 138, 134, 124],
    "SA-537-1": [138, 138, 138, 138, 138, 138, 134, 117, 82],
}
DENSITY = {"carbon": 7850.0, "stainless": 7930.0}


def normalize_material(material: str | None) -> str | None:
    """``"A 516 Gr. 70"`` -> ``SA-516-70``. ``None`` si no se reconoce."""
    if not material:
        return None
    m = material.upper().replace("GR.", "-").replace("GR", "-").replace("TP", "").replace("TYPE", "")
    m = re.sub(r"[\s_]+", "-", m)
    m = re.sub(r"-+", "-", m)
    m = re.sub(r"^S?A-?", "SA-", m)
    for key in sorted(_S, key=len, reverse=True):
        if m.startswith(key) or m.replace("-", "") == key.replace("-", ""):
            return key
    for key in sorted(_S, key=len, reverse=True):
        if key.replace("-", "") in m.replace("-", ""):
            return key
    return None


def allowable_stress(material: str | None, temperature_c: float) -> float | None:
    key = normalize_material(material)
    if key is None:
        return None
    row = _S[key]
    t = max(temperature_c, _TEMPS[0])
    if t >= _TEMPS[-1]:
        return float(row[-1])
    for i in range(len(_TEMPS) - 1):
        if _TEMPS[i] <= t <= _TEMPS[i + 1]:
            f = (t - _TEMPS[i]) / (_TEMPS[i + 1] - _TEMPS[i])
            return row[i] + (row[i + 1] - row[i]) * f
    return float(row[0])


def is_stainless(material: str | None) -> bool:
    m = (material or "").upper()
    return any(k in m for k in ("304", "316", "321", "347", "INOX", "STAINLESS", "SS"))


def steel_density(material: str | None) -> float:
    return DENSITY["stainless"] if is_stainless(material) else DENSITY["carbon"]

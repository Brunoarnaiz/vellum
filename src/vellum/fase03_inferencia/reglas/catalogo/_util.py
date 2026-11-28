from __future__ import annotations

import re

from vellum.core.contrato import esquema as S
from vellum.core.contrato.esquema import EquipmentType, mm
from vellum.core.normas import tuberia as PIPE


def nozzle_nps(n: S.Nozzle) -> float | None:
    if n.size.value is None:
        return None
    sysname = (n.size_system.value or "NPS").upper()
    try:
        if sysname == "DN" or (n.size.unit or "").lower() == "mm":
            return PIPE.dn_to_nps(int(round(n.size.value)))
        return PIPE._norm_nps(float(n.size.value))
    except (KeyError, ValueError):
        return None


def is_vessel(m: S.EquipmentModel) -> bool:
    return m.etype not in (EquipmentType.PUMP, EquipmentType.COMPRESSOR)


def metric_diameter(text: str | None) -> float | None:
    """``"M30"``, ``"M 64"``, ``"M30 - 5.6"`` → 30.0."""
    if not text:
        return None
    m = re.search(r"\bM\s?(\d{1,3}(?:[.,]\d)?)\b", str(text).upper())
    return float(m.group(1).replace(",", ".")) if m else None


def shell_thickness(m: S.EquipmentModel) -> float | None:
    t = mm(m.shell.thickness)
    if t is None and m.shell.sections:
        ts = [mm(s.thickness) for s in m.shell.sections if mm(s.thickness) is not None]
        t = min(ts) if ts else None
    return t


def fmt(v: float, nd: int = 1) -> str:
    s = f"{v:,.{nd}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return s[:-2] if s.endswith(",0") else s

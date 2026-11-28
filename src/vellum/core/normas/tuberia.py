"""Tubería: diámetro exterior y espesores (ASME B36.10M / B36.19M), equivalencia NPS ↔ DN.

Valores en mm. Fuente: tablas publicadas de ASME B36.10M; verificar contra la
edición vigente antes de usar para cálculo. Para el modelo 3D bastan.
"""
from __future__ import annotations

# NPS -> (DN, OD mm)
_PIPE: dict[float, tuple[int, float]] = {
    0.5: (15, 21.3), 0.75: (20, 26.7), 1: (25, 33.4), 1.25: (32, 42.2), 1.5: (40, 48.3),
    2: (50, 60.3), 2.5: (65, 73.0), 3: (80, 88.9), 3.5: (90, 101.6), 4: (100, 114.3),
    5: (125, 141.3), 6: (150, 168.3), 8: (200, 219.1), 10: (250, 273.0), 12: (300, 323.8),
    14: (350, 355.6), 16: (400, 406.4), 18: (450, 457.0), 20: (500, 508.0), 22: (550, 559.0),
    24: (600, 610.0), 26: (650, 660.0), 28: (700, 711.0), 30: (750, 762.0), 32: (800, 813.0),
    34: (850, 864.0), 36: (900, 914.0), 40: (1000, 1016.0), 42: (1050, 1067.0), 48: (1200, 1219.0),
}
NPS_SERIES: list[float] = sorted(_PIPE)
_DN_TO_NPS = {dn: nps for nps, (dn, _) in _PIPE.items()}

# NPS -> {schedule: espesor mm}
_WALL: dict[float, dict[str, float]] = {
    0.5: {"STD": 2.77, "40": 2.77, "XS": 3.73, "80": 3.73, "160": 4.78, "XXS": 7.47},
    0.75: {"STD": 2.87, "40": 2.87, "XS": 3.91, "80": 3.91, "160": 5.56, "XXS": 7.82},
    1: {"STD": 3.38, "40": 3.38, "XS": 4.55, "80": 4.55, "160": 6.35, "XXS": 9.09},
    1.25: {"STD": 3.56, "40": 3.56, "XS": 4.85, "80": 4.85, "160": 6.35, "XXS": 9.70},
    1.5: {"STD": 3.68, "40": 3.68, "XS": 5.08, "80": 5.08, "160": 7.14, "XXS": 10.15},
    2: {"STD": 3.91, "40": 3.91, "XS": 5.54, "80": 5.54, "160": 8.74, "XXS": 11.07},
    2.5: {"STD": 5.16, "40": 5.16, "XS": 7.01, "80": 7.01, "160": 9.53, "XXS": 14.02},
    3: {"STD": 5.49, "40": 5.49, "XS": 7.62, "80": 7.62, "160": 11.13, "XXS": 15.24},
    3.5: {"STD": 5.74, "40": 5.74, "XS": 8.08, "80": 8.08},
    4: {"STD": 6.02, "40": 6.02, "XS": 8.56, "80": 8.56, "160": 13.49, "XXS": 17.12},
    5: {"STD": 6.55, "40": 6.55, "XS": 9.53, "80": 9.53, "160": 15.88, "XXS": 19.05},
    6: {"STD": 7.11, "40": 7.11, "XS": 10.97, "80": 10.97, "160": 18.26, "XXS": 21.95},
    8: {"STD": 8.18, "40": 8.18, "XS": 12.70, "80": 12.70, "160": 23.01, "XXS": 22.23},
    10: {"STD": 9.27, "40": 9.27, "XS": 12.70, "80": 15.09, "160": 28.58, "XXS": 25.40},
    12: {"STD": 9.53, "40": 10.31, "XS": 12.70, "80": 17.48, "160": 33.32, "XXS": 25.40},
    14: {"STD": 9.53, "40": 11.13, "XS": 12.70, "80": 19.05, "160": 35.71},
    16: {"STD": 9.53, "40": 12.70, "XS": 12.70, "80": 21.44, "160": 40.49},
    18: {"STD": 9.53, "40": 14.27, "XS": 12.70, "80": 23.83, "160": 45.24},
    20: {"STD": 9.53, "40": 15.09, "XS": 12.70, "80": 26.19, "160": 50.01},
    24: {"STD": 9.53, "40": 17.48, "XS": 12.70, "80": 30.96, "160": 59.54},
}


def _norm_nps(nps: float) -> float:
    for k in NPS_SERIES:
        if abs(k - nps) < 1e-6:
            return k
    raise KeyError(f"NPS {nps} fuera de la serie estándar")


def is_standard_nps(nps: float) -> bool:
    try:
        _norm_nps(nps)
        return True
    except KeyError:
        return False


def pipe_od(nps: float) -> float:
    return _PIPE[_norm_nps(nps)][1]


def nps_to_dn(nps: float) -> int:
    return _PIPE[_norm_nps(nps)][0]


def dn_to_nps(dn: int) -> float:
    if dn not in _DN_TO_NPS:
        raise KeyError(f"DN {dn} fuera de la serie estándar")
    return _DN_TO_NPS[dn]


def wall_thickness(nps: float, schedule: str | None = None) -> float:
    """Espesor de pared en mm. Sin schedule: STD. Para NPS > 24, STD = 9,53 mm."""
    sch = (schedule or "STD").upper().replace("SCH", "").replace(".", "").strip() or "STD"
    if sch.endswith("S") and sch[:-1].isdigit():  # 40S, 80S (B36.19M)
        sch = sch[:-1]
    k = _norm_nps(nps)
    if k not in _WALL:
        return 12.70 if sch in ("XS", "80") else 9.53
    table = _WALL[k]
    return table.get(sch, table["STD"])


def step_nps(nps: float, steps: int) -> float:
    """Tamaño estándar ``steps`` escalones por encima (o por debajo) de ``nps``."""
    usual = [s for s in NPS_SERIES if s not in (1.25, 2.5, 3.5, 5, 22, 26, 28, 32, 34)]
    k = _norm_nps(nps)
    series = usual if k in usual else NPS_SERIES
    i = series.index(k) + steps
    return series[max(0, min(len(series) - 1, i))]

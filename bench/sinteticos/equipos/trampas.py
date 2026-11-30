"""Variantes con trampas de SYN-C-1101: el mismo plano con un solo fallo de ingeniería inyectado cada vez.

Cada trampa declara los faults que el pipeline debería emitir. El informe de ``puntuar`` dice si los emitió o no.
Que una trampa no se detecte no es un fallo del generador, es justo lo que el banco quiere medir. La verdad de cada
variante es lo que el plano dibuja (incluido el fallo): el pipeline tiene que leerlo bien y además señalarlo.
"""
from __future__ import annotations

from ..modelo import Equipo
from . import c1101


BASE = {"tag": "SYN-C-1101", "rev": "1"}  # plano limpio del que sale cada trampa: los faults se cuentan sobre él


def _base(tag: str, num: int, motivo: str) -> Equipo:
    e = c1101.construir()
    e.tag = tag
    e.numero_plano = f"SYN-{num}-GA-001"
    e.trampa = motivo
    return e


def t1_rating() -> tuple[Equipo, list[dict]]:
    e = _base("SYN-C-1191", 1191, "presión de diseño 17 bar con bridas #150 (a 160 °C admiten ~15,6 bar)")
    e.diseno.p_int = 17.0
    return e, [{"trampa": e.trampa, "codigos": ["FLANGE_RATING", "MIN_CLASS"], "base": BASE}]


def t2_choque() -> tuple[Equipo, list[dict]]:
    e = _base("SYN-C-1192", 1192, "N7 (4\") metida en la huella de M3 (24\"): misma cota, 5° de diferencia")
    n7 = e.boquilla("N7")
    n7.z, n7.orient = 7300, 40
    return e, [{"trampa": e.trampa, "codigos": ["NOZZLE_SPACING", "NOZZLE_COLLISION", "DECLASH"], "base": BASE}]


def t3_envolvente() -> tuple[Equipo, list[dict]]:
    e = _base("SYN-C-1193", 1193, "N2 de virola por encima de la tangencia superior (+27450 con TL-TL 27300)")
    e.boquilla("N2").z = 27450
    return e, [{"trampa": e.trampa, "codigos": ["NOZZLE_ENVELOPE"], "base": BASE}]


def t4_orientacion() -> tuple[Equipo, list[dict]]:
    e = _base("SYN-C-1194", 1194, "M4 dibujada a 225° en planta y en alzado, pero rotulada «135º»")
    m4 = e.boquilla("M4")
    m4.orient, m4.orient_rotulo = 225, 135
    return e, [{"trampa": e.trampa, "codigos": ["THETA_FROM_PLAN", "RECONCILIATION", "CONFLICT"], "base": BASE}]


def t5_pesos() -> tuple[Equipo, list[dict]]:
    e = _base("SYN-C-1195", 1195, "peso de operación (48.000 kg) menor que el vacío (51.892 kg)")
    p = e.pesos()
    p["operating"] = 48000
    e.pesos_forzados = p
    return e, [{"trampa": e.trampa, "codigos": ["WEIGHT_ORDER"], "base": BASE}]


def t6_prueba() -> tuple[Equipo, list[dict]]:
    e = _base("SYN-C-1196", 1196, "prueba hidráulica de taller 7,0 bar: 1,08 × diseño (UG-99 pide ≥1,3 × MAWP)")
    e.p_prueba_forzada = 7.0
    return e, [{"trampa": e.trampa, "codigos": ["TEST_PRESSURE"], "base": BASE}]


def t7_brida_dentro() -> tuple[Equipo, list[dict]]:
    e = _base("SYN-C-1197", 1197, "N9 con proyección 1000 desde el eje: la brida queda dentro de la virola (R=1116)")
    e.boquilla("N9").proyeccion = 1000
    return e, [{"trampa": e.trampa, "codigos": ["NOZZLE_ENVELOPE", "FLANGE_OUTSIDE_SHELL"], "base": BASE}]


TRAMPAS = [t1_rating, t2_choque, t3_envolvente, t4_orientacion, t5_pesos, t6_prueba, t7_brida_dentro]

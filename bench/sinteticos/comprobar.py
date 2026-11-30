"""Comprobaciones internas del modelo: un plano «limpio» tiene que serlo de verdad.

No sustituyen a los validadores de Vellum: sirven para que el generador no publique por error un equipo con
choques o incoherencias que luego se confundan con fallos del pipeline. Las trampas se inyectan después, a
propósito, y se declaran en su lista de faults esperados.
"""
from __future__ import annotations

import math

from .modelo import Boquilla, Equipo


def _huella(e: Equipo, b: Boquilla) -> float:
    """Radio de la huella de la boquilla sobre la envolvente: placa de refuerzo o brida, la mayor."""
    r = b.brida().od / 2
    if b.refuerzo:
        r = max(r, b.refuerzo[0] / 2)
    return r


def problemas(e: Equipo) -> list[str]:
    out: list[str] = []
    marcas = [b.marca for b in e.boquillas]
    for m in sorted({m for m in marcas if marcas.count(m) > 1}):
        out.append(f"marca duplicada {m}")
    virola = [b for b in e.boquillas if b.ubicacion == "shell"]
    for b in virola:
        if b.z is None:
            out.append(f"{b.marca}: sin cota")
            continue
        r = _huella(e, b)
        if b.z - r < 50 or b.z + r > e.tl_tl - 50:
            out.append(f"{b.marca}: la huella pisa una línea de tangencia (z={b.z}, r={r:.0f})")
        ro = e.ro_en(b.z)
        minimo = ro + e.diseno.aislamiento_mm + b.brida().thickness + 100
        if b.proyeccion < minimo:
            out.append(f"{b.marca}: proyección {b.proyeccion} < {minimo:.0f} (aislamiento + brida)")
    for i, a in enumerate(virola):
        for b in virola[i + 1:]:
            ra, rb = _huella(e, a), _huella(e, b)
            R = (e.ro_en(a.z) + e.ro_en(b.z)) / 2
            dtheta = math.radians(abs((a.orient - b.orient + 180) % 360 - 180))
            arco = R * dtheta
            dz = abs(a.z - b.z)
            if math.hypot(arco, dz) < ra + rb + 20:
                out.append(f"choque {a.marca}-{b.marca}: separación {math.hypot(arco, dz):.0f} < {ra + rb + 20:.0f}")
    for arriba in (True, False):
        loc = "top_head" if arriba else "bottom_head"
        bs = [b for b in e.boquillas if b.ubicacion == loc]
        di = e.di_sup if arriba else e.di_inf
        for b in bs:
            if b.radial + _huella(e, b) > 0.4 * di + 1e-6 and b.radial > 0:
                out.append(f"{b.marca}: fuera del 80 % central del fondo (radial {b.radial} + {_huella(e, b):.0f})")
        for i, a in enumerate(bs):
            for b in bs[i + 1:]:
                ax = (a.radial * math.sin(math.radians(a.orient)), a.radial * math.cos(math.radians(a.orient)))
                bx = (b.radial * math.sin(math.radians(b.orient)), b.radial * math.cos(math.radians(b.orient)))
                if a.direccion == "codo" or b.direccion == "codo":
                    continue
                if math.dist(ax, bx) < _huella(e, a) + _huella(e, b) + 20:
                    out.append(f"choque en fondo {a.marca}-{b.marca}")
        if not arriba and e.faldon:
            ri = (e.faldon.od or 0) / 2 - e.faldon.espesor
            for b in bs:
                if b.direccion != "codo" and b.radial + _huella(e, b) > ri - 100:
                    out.append(f"{b.marca}: no cabe dentro del faldón")
                if b.direccion != "codo" and b.proyeccion > e.faldon.altura - 300:
                    out.append(f"{b.marca}: la brida baja hasta el anillo base")
    for t in e.tramos:
        req = e.espesor_requerido(t)
        if t.espesor + 1e-6 < req:
            out.append(f"tramo {t.di}/{t.largo}: espesor {t.espesor} < requerido {req:.1f}")
    clase = e.clase_minima()
    for b in e.boquillas:
        if b.clase < clase:
            out.append(f"{b.marca}: clase {b.clase} < mínima {clase} a {e.diseno.p_int} bar / {e.diseno.t_diseno} °C")
    if e.mawp() < e.diseno.p_int:
        out.append(f"MAWP {e.mawp()} < presión de diseño {e.diseno.p_int}")
    zs = [bd.z for bd in e.bandejas]
    for b in virola:
        if b.marca.startswith("M"):
            cerca = [z for z in zs if abs(z - b.z) < b.brida().od / 2 + 60]
            if cerca:
                out.append(f"{b.marca}: boca de hombre a la altura de una bandeja ({cerca})")
    return out

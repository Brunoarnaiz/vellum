"""Puntúa lo que sacó el pipeline de Vellum frente a la verdad del generador, campo a campo.

Lee del almacén local (``--almacen local:<dir>``) el ``equipment.json`` final de cada equipo y revisión, los faults,
las preguntas de revisión y la comparación con el IFC de referencia (G11), y escribe un informe en Markdown.

Tolerancias: longitudes ±5 mm (±0,5 % si pasan de 10 m), ángulos ±2°, presiones y temperaturas ±1 %, pesos ±2 %,
tamaños, clases y textos exactos (normalizados).
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from vellum.core.contrato import esquema as S
from vellum.core.contrato.esquema import EquipmentModel


@dataclass
class Resultado:
    tag: str
    rev: str
    filas: list[tuple[str, str, object, object, bool]] = field(default_factory=list)  # grupo, campo, verdad, leído, ok
    g11: dict | None = None
    faults: dict[str, int] = field(default_factory=dict)
    preguntas: list[str] = field(default_factory=list)
    esperados: list[dict] = field(default_factory=list)

    def ok(self, grupo: str | None = None) -> tuple[int, int]:
        fs = [f for f in self.filas if grupo is None or f[0] == grupo]
        return sum(1 for f in fs if f[4]), len(fs)


def _v(campo, unidad: str | None = None):
    if campo is None:
        return None
    if unidad:
        return S.si(campo, unidad)
    v = getattr(campo, "value", None)
    return v.value if hasattr(v, "value") else v


def _cmp_long(a, b) -> bool:
    if a is None or b is None:
        return False
    return abs(a - b) <= max(5.0, 0.005 * abs(a))


def _cmp_rel(a, b, rel) -> bool:
    if a is None or b is None:
        return False
    return abs(a - b) <= max(rel * abs(a), 0.05)


def _cmp_ang(a, b) -> bool:
    if a is None or b is None:
        return False
    d = abs(a - b) % 360
    return min(d, 360 - d) <= 2.0


def _txt(x) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(x or "").upper())


def comparar(verdad: EquipmentModel, leido: EquipmentModel, tag: str, rev: str) -> Resultado:
    r = Resultado(tag, rev)

    def fila(grupo, campo, tv, lv, ok):
        if tv is None:
            return
        r.filas.append((grupo, campo, tv, lv, ok))

    def L(grupo, campo, ft, fl):
        tv, lv = _v(ft, "mm"), _v(fl, "mm")
        fila(grupo, campo, tv, lv, _cmp_long(tv, lv))

    # envolvente
    L("envolvente", "diámetro interior", verdad.shell.inside_diameter, leido.shell.inside_diameter)
    L("envolvente", "TL-TL", verdad.shell.tangent_length, leido.shell.tangent_length)
    L("envolvente", "espesor", verdad.shell.thickness, leido.shell.thickness)
    vt, lt = verdad.shell.sections, leido.shell.sections
    if vt:
        fila("envolvente", "nº de tramos", len(vt), len(lt), len(vt) == len(lt))
        for i, s in enumerate(vt):
            ls = lt[i] if i < len(lt) else None
            for nombre, a in (("Ø int.", "inside_diameter"), ("Ø int. arriba", "inside_diameter_top"),
                              ("largo", "length"), ("espesor", "thickness")):
                L("envolvente", f"tramo {i + 1} {nombre}", getattr(s, a), getattr(ls, a) if ls else None)
    for nombre, hv, hl in (("superior", verdad.top_head, leido.top_head), ("inferior", verdad.bottom_head,
                                                                            leido.bottom_head)):
        tv, lv = _v(hv.type), _v(hl.type)
        fila("fondos", f"tipo {nombre}", tv, lv, tv == lv)
        L("fondos", f"espesor {nombre}", hv.thickness, hl.thickness)
    # soporte
    tv, lv = _v(verdad.support.type), _v(leido.support.type)
    fila("soporte", "tipo", tv, lv, tv == lv)
    if verdad.support.skirt:
        sv, sl = verdad.support.skirt, leido.support.skirt
        for nombre, a in (("altura", "height"), ("Ø exterior", "outside_diameter"), ("espesor", "thickness"),
                          ("anillo Ø ext.", "base_ring_od"), ("anillo Ø int.", "base_ring_id"),
                          ("anillo espesor", "base_ring_thickness"), ("círculo de pernos", "bolt_circle")):
            L("soporte", f"faldón {nombre}", getattr(sv, a), getattr(sl, a) if sl else None)
        tv, lv = _v(sv.bolt_count), _v(sl.bolt_count) if sl else None
        fila("soporte", "faldón nº pernos", tv, lv, tv == lv)
        tv, lv = _v(sv.bolt_size), _v(sl.bolt_size) if sl else None
        fila("soporte", "faldón métrica pernos", tv, lv, _txt(tv) == _txt(lv))
    # boquillas
    por_marca = {n.key: n for n in leido.nozzles}
    for nv in verdad.nozzles:
        nl = por_marca.get(nv.key)
        g = f"boquilla {nv.key}"
        fila("boquillas", f"{nv.key} existe", True, nl is not None, nl is not None)
        if nl is None:
            continue
        tv, lv = _v(nv.size), _v(nl.size)
        fila("boquillas", f"{nv.key} tamaño", tv, lv, tv is not None and lv is not None and abs(tv - lv) < 1e-6)
        tv, lv = _v(nv.rating), _v(nl.rating)
        fila("boquillas", f"{nv.key} clase", tv, lv, tv == lv)
        tv, lv = _v(nv.location), _v(nl.location)
        fila("boquillas", f"{nv.key} ubicación", tv, lv, tv == lv)
        if _v(nv.elevation, "mm") is not None:
            L("boquillas", f"{nv.key} elevación", nv.elevation, nl.elevation)
        if _v(nv.location) == "shell" or _v(nv.radial_offset, "mm"):
            tv, lv = _v(nv.orientation, "deg"), _v(nl.orientation, "deg")
            fila("boquillas", f"{nv.key} orientación", tv, lv, _cmp_ang(tv, lv))
        L("boquillas", f"{nv.key} proyección", nv.projection, nl.projection)
        if _v(nv.radial_offset, "mm"):
            L("boquillas", f"{nv.key} desplazamiento radial", nv.radial_offset, nl.radial_offset)
    extra = sorted(set(por_marca) - {n.key for n in verdad.nozzles})
    if extra:
        r.filas.append(("boquillas", f"marcas inventadas: {', '.join(extra)}", 0, len(extra), False))
    # diseño y pesos
    d, dl = verdad.design, leido.design
    for nombre, a, u, rel in (("presión de diseño", "design_pressure", "barg", 0.01),
                              ("temperatura de diseño", "design_temperature", "°C", 0.01),
                              ("MDMT", "min_design_temperature", "°C", 0.01),
                              ("presión de operación", "operating_pressure", "barg", 0.01),
                              ("temperatura de operación", "operating_temperature", "°C", 0.01),
                              ("presión de prueba", "test_pressure", "barg", 0.01),
                              ("corrosión", "corrosion_allowance", "mm", 0.01),
                              ("capacidad", "capacity", "m3", 0.02)):
        tv, lv = _v(getattr(d, a), u), _v(getattr(dl, a), u)
        fila("diseño", nombre, tv, lv, _cmp_rel(tv, lv, rel))
    for nombre, a in (("vacío", "empty"), ("operación", "operating"), ("prueba", "test")):
        tv, lv = _v(getattr(verdad.weights, a), "kg"), _v(getattr(leido.weights, a), "kg")
        fila("pesos", nombre, tv, lv, _cmp_rel(tv, lv, 0.02))
    if verdad.platforms:
        fila("plataformas", "nº", len(verdad.platforms), len(leido.platforms),
             len(verdad.platforms) == len(leido.platforms))
    return r


def _cargar(p: Path) -> EquipmentModel:
    return EquipmentModel.model_validate_json(p.read_text(encoding="utf-8"))


def _tablas(alm: Path, nombre: str) -> list[dict]:
    p = alm / "tablas" / f"{nombre}.json"
    if not p.exists():
        return []
    d = json.loads(p.read_text(encoding="utf-8"))
    return d if isinstance(d, list) else d.get("rows", [])


def puntuar(out: Path, alm: Path) -> list[Resultado]:
    res: list[Resultado] = []
    finales: dict[tuple[str, str], Path] = {}
    for p in sorted((alm / "storage" / "reports").glob("*/*/equipment.json"), key=lambda q: q.stat().st_mtime):
        m = json.loads(p.read_text(encoding="utf-8"))
        finales[(m["tag"]["value"], str(m["rev"]))] = p
    g11 = {}
    arts = {a["artifact_id"]: a for a in _tablas(alm, "ifc_artifacts")}
    for c in _tablas(alm, "reference_comparisons"):
        a = arts.get(c["artifact_id"])
        if a:
            g11[(a["tag"], str(a["rev"]))] = c
    preguntas: dict[tuple[str, str], list[str]] = {}
    for q in _tablas(alm, "review_questions"):
        preguntas.setdefault((q["tag"], str(q["rev"])), []).append(q["question_text"])
    for vpath in sorted((out / "verdad").glob("*_rev*.modelo.json")):
        mt = re.match(r"(.+)_rev(\d+)\.modelo$", vpath.stem.replace(".modelo", ".modelo"))
        tag, n = re.match(r"(.+)_rev(\d+)", vpath.name).groups()
        verdad = _cargar(vpath)
        clave = (tag, str(verdad.rev))
        if clave not in finales:
            r = Resultado(tag, verdad.rev)
            r.filas.append(("pipeline", "sin modelo final", True, None, False))
            res.append(r)
            continue
        leido = _cargar(finales[clave])
        r = comparar(verdad, leido, tag, verdad.rev)
        r.g11 = g11.get(clave)
        fp = finales[clave].parent / "faults.json"
        if fp.exists():
            for f in json.loads(fp.read_text(encoding="utf-8")).get("faults", []):
                k = f"{f.get('rule')} ({f.get('severity')})"
                r.faults[k] = r.faults.get(k, 0) + 1
        r.preguntas = preguntas.get(clave, [])
        esp = out / "verdad" / f"{tag}_rev{n}.faults_esperados.json"
        if esp.exists():
            r.esperados = json.loads(esp.read_text(encoding="utf-8"))
        res.append(r)
    return res


def detectados(r: Resultado, base: Resultado | None, codigos: list[str]) -> list[str]:
    """Faults esperados que la trampa emite más veces que su plano limpio (los del limpio no cuentan)."""
    out = []
    for k, n in r.faults.items():
        if any(c in k for c in codigos) and n > (base.faults.get(k, 0) if base else 0):
            out.append(f"{k} ×{n - (base.faults.get(k, 0) if base else 0)}")
    return out


def informe(res: list[Resultado]) -> str:
    out = ["# Banco sintético: pipeline de Vellum frente a la verdad", ""]
    out.append("| Equipo | Rev | Campos correctos | Envolvente | Soporte | Boquillas | Diseño | Pesos | G11 |")
    out.append("|---|---|---|---|---|---|---|---|---|")
    trampas = [r for r in res if r.esperados]
    for r in res:
        def pct(g=None):
            a, b = r.ok(g)
            return f"{a}/{b}" if b else "—"
        g = f"{r.g11['status']} {r.g11['metrics'].get('score', 0):.1f}" if r.g11 else "—"
        out.append(f"| {r.tag} | {r.rev} | {pct()} | {pct('envolvente')} | {pct('soporte')} | {pct('boquillas')} | "
                   f"{pct('diseño')} | {pct('pesos')} | {g} |")
    if trampas:
        por = {(x.tag, str(x.rev)): x for x in res}
        n_ok = sum(1 for r in trampas for e in r.esperados
                   if detectados(r, por.get((e.get("base", {}).get("tag"), str(e.get("base", {}).get("rev")))),
                                 e["codigos"]))
        out += ["", f"**Trampas detectadas: {n_ok} de {sum(len(r.esperados) for r in trampas)}.**"]
    por_clave = {(r.tag, str(r.rev)): r for r in res}
    for r in res:
        out += ["", f"## {r.tag} rev {r.rev}", ""]
        if r.g11:
            m = r.g11["metrics"]
            out.append(f"**G11 frente al IFC de referencia:** {r.g11['status']} · nota {m.get('score', 0):.1f} · "
                       f"recall de boquillas {m.get('nozzle_recall', 0):.2f} · error medio de boquilla "
                       f"{m.get('nozzle_pos_mean_mm', 0):.0f} mm · IoU {m.get('iou', 0):.2f}")
            if r.g11.get("notes"):
                out.append(f"> {r.g11['notes']}")
            out.append("")
        fallos = [f for f in r.filas if not f[4]]
        out.append(f"**Fallos ({len(fallos)} de {len(r.filas)} campos):**")
        out.append("")
        out.append("| Grupo | Campo | Verdad | Pipeline |")
        out.append("|---|---|---|---|")
        for grupo, campo, tv, lv, _ in fallos:
            fmt = lambda x: f"{x:.1f}" if isinstance(x, float) else str(x)
            out.append(f"| {grupo} | {campo} | {fmt(tv)} | {fmt(lv) if lv is not None else '— (sin valor)'} |")
        if r.esperados:
            out += ["", "**Faults esperados (trampas):**", ""]
            for e in r.esperados:
                base = por_clave.get((e.get("base", {}).get("tag"), str(e.get("base", {}).get("rev"))))
                nuevos = detectados(r, base, e["codigos"])
                marca = f"✔ detectado ({', '.join(nuevos)})" if nuevos else "✘ NO detectado"
                out.append(f"- {marca}: {e['trampa']} (espera {', '.join(e['codigos'])})")
        if r.faults:
            out += ["", "**Faults emitidos:** " + ", ".join(f"{k} ×{v}" for k, v in sorted(r.faults.items(),
                                                                                        key=lambda kv: -kv[1]))]
        if r.preguntas:
            out += ["", "**Preguntas al ingeniero:**", ""] + [f"- {q}" for q in r.preguntas]
    return "\n".join(out) + "\n"

"""Recuperación de parámetros de cualquier malla de equipo: eje, tramos de envolvente, tangencias, fondos, soportes y
boquillas.

Viene de hack-tc03: ``ga2model/compare/mesh_compare.py`` (bloque «Recuperación de parámetros»).
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import trimesh

from ..lectura import ElementMesh, iter_meshes
from .modelos import AXES, Part, Recovered, RecoveredNozzle, ShellRun


def _parts(elements: list[ElementMesh]) -> list[Part]:
    out = []
    for e in elements:
        m = trimesh.Trimesh(e.mesh.vertices, e.mesh.faces, process=False)
        m.merge_vertices(digits_vertex=3)
        comps = m.split(only_watertight=False) if len(m.faces) < 400000 else [m]
        for c in comps:
            if len(c.faces) >= 2:
                out.append(Part(c, e.guid))
    return out


def _radial(points: np.ndarray, axis: np.ndarray, center: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    s = points @ axis
    perp = points - np.outer(s, axis) - (center - axis * (center @ axis))
    return s, np.linalg.norm(perp, axis=1)


def _choose_axis(parts: list[Part]) -> tuple[str, np.ndarray]:
    """Eje del cuerpo: el de máxima circularidad de la pieza más grande."""
    big = max(parts, key=lambda p: p.mesh.area)
    pts, _ = trimesh.sample.sample_surface(big.mesh, 4000, seed=1)
    best, best_score = "z", math.inf
    for name, ax in AXES.items():
        s = pts @ ax
        lo, hi = np.percentile(s, [20, 80])
        mid = pts[(s >= lo) & (s <= hi)] if hi > lo else pts
        others = [i for i in range(3) if AXES[name][i] == 0]
        c2 = (mid[:, others].max(axis=0) + mid[:, others].min(axis=0)) / 2
        r = np.linalg.norm(mid[:, others] - c2, axis=1)
        if r.mean() < 1e-6:
            continue
        score = r.std() / r.mean()
        if score < best_score - 1e-3:
            best, best_score = name, score
    ax = AXES[best]
    others = [i for i in range(3) if ax[i] == 0]
    bpts = big.mesh.vertices
    center = np.zeros(3)
    center[others] = (bpts[:, others].max(axis=0) + bpts[:, others].min(axis=0)) / 2
    return best, center


def recover(source: str | Path | list[ElementMesh], *, sample_count: int = 30000) -> Recovered:
    elements = source if isinstance(source, list) else iter_meshes(source)
    parts = _parts(elements)
    if not parts:
        raise ValueError("IFC sin geometría")
    axis_name, center = _choose_axis(parts)
    ax = AXES[axis_name]
    for p in parts:
        pts, _ = trimesh.sample.sample_surface(p.mesh, min(3000, max(200, int(p.mesh.area / 2000))), seed=2)
        pts = np.vstack([pts, p.mesh.vertices])
        s, r = _radial(pts, ax, center)
        p.s_min, p.s_max, p.r_max = float(s.min()), float(s.max()), float(r.max())
        cen = p.mesh.bounds.mean(axis=0)
        _, rc = _radial(cen[None, :], ax, center)
        p.r_center = float(rc[0])
        p.has_axis_points = bool(np.any(r < 0.05 * max(p.r_max, 1.0)))
        # perfil radial a lo largo de la pieza: ¿se estrecha?
        if p.s_max - p.s_min > 1:
            bins = np.linspace(p.s_min, p.s_max, 9)
            idx = np.clip(np.digitize(s, bins) - 1, 0, 7)
            rmax = np.array([r[idx == i].max() if np.any(idx == i) else np.nan for i in range(8)])
            rmax = rmax[~np.isnan(rmax)]
            p.tapered = bool(len(rmax) > 2 and (rmax.max() - rmax.min()) > 0.05 * rmax.max())
    R_main = max(p.r_max for p in parts if p.r_center < 0.1 * p.r_max + 1)
    for p in parts:
        p.coaxial = p.r_center < max(0.08 * R_main, 15.0) and p.r_max > 0.45 * R_main

    rec = Recovered(axis=axis_name, axis_point=center.round(3).tolist(), n_parts=len(parts))
    allv = np.vstack([p.mesh.vertices for p in parts])
    rec.overall_min = allv.min(axis=0).round(3).tolist()
    rec.overall_max = allv.max(axis=0).round(3).tolist()

    body = [p for p in parts if p.coaxial]
    # tramos de envolvente: piezas coaxiales no estrechadas, con puntos en el eje o huecas
    cyl = sorted([p for p in body if not p.tapered], key=lambda p: p.s_min)
    tap = [p for p in body if p.tapered]
    flat = [p for p in cyl if p.has_axis_points and (p.s_max - p.s_min) < 0.1 * 2 * p.r_max]
    cyl = [p for p in cyl if p not in flat]
    heads = [p for p in tap if p.has_axis_points] + flat
    cones = [p for p in tap if not p.has_axis_points]
    if heads:
        h_lo = min(heads, key=lambda p: p.s_min)
        h_hi = max(heads, key=lambda p: p.s_max)
    else:
        h_lo = h_hi = None
    # la envolvente está entre los fondos; lo que queda por debajo del fondo inferior es soporte
    shell_parts = cyl
    if h_lo is not None and h_hi is not None and h_lo is not h_hi:
        s_lo, s_hi = h_lo.s_max, h_hi.s_min
        shell_parts = [p for p in cyl if p.s_min >= s_lo - 50 and p.s_max <= s_hi + 50]
        supports = [p for p in cyl if p not in shell_parts]
    else:
        supports = []
    if not shell_parts and cyl:
        # sin dos fondos identificados: encadenar virolas contiguas del mismo diámetro
        chains = _chain_courses(cyl)
        best = max(chains, key=lambda ch: ch[-1].s_max - ch[0].s_min)
        shell_parts = best
        supports = [p for p in cyl if p not in best]
        rec.warnings.append(f"envolvente por encadenado de {len(best)} virola(s); fondos no identificados")
    runs = [ShellRun(diameter=round(2 * p.r_max, 2), s_start=round(p.s_min, 2), s_end=round(p.s_max, 2))
            for p in shell_parts]
    runs += [ShellRun(diameter=round(2 * p.r_max, 2), s_start=round(p.s_min, 2), s_end=round(p.s_max, 2),
                      kind="cone") for p in cones]
    rec.runs = sorted(runs, key=lambda r: r.s_start)
    if shell_parts:
        main = max(shell_parts, key=lambda p: p.s_max - p.s_min)
        rec.shell_diameter = round(2 * main.r_max, 2)
        rec.s_btl = round(min(p.s_min for p in shell_parts), 2)
        rec.s_ttl = round(max(p.s_max for p in shell_parts + cones), 2)
        rec.tangent_length = round(rec.s_ttl - rec.s_btl, 2)
    elif body:  # malla fundida: perfil radial
        _fused_profile(rec, body, ax, center)
    _head_depths(rec, heads, R_main)
    rec.body_min = round(min(p.s_min for p in body), 2) if body else 0.0
    rec.body_max = round(max(p.s_max for p in body), 2) if body else 0.0

    # piezas no coaxiales y fondos "pequeños": boquillas o soportes
    attach = [p for p in parts if not p.coaxial]
    clusters = _cluster(attach)
    zmin = float(allv[:, 2].min())
    nozzles = []
    support_bottom = min([float(p.mesh.vertices[:, 2].min()) for p in supports], default=None)
    for cl in clusters:
        pts = np.vstack([p.mesh.vertices for p in cl])
        s, r = _radial(pts, ax, center)
        # soporte: toca el plano más bajo del equipo (z mínima del mundo)
        if pts[:, 2].min() <= zmin + 5.0:
            zb = float(pts[:, 2].min())
            support_bottom = zb if support_bottom is None else min(support_bottom, zb)
            continue
        nz = _nozzle_from_points(pts, ax, center, rec, R_main)
        if nz is not None:
            nz.sources = sorted({p.source for p in cl})
            nozzles.append(nz)
    rec.support_bottom = None if support_bottom is None else round(support_bottom, 2)
    rec.nozzles = sorted(nozzles, key=lambda n: (round(n.elevation), n.orientation_deg or 0))
    return rec


def _head_depths(rec: Recovered, heads: list[Part], r_main: float) -> None:
    """Profundidad de cada fondo, solo si hay un fondo de verdad en ese extremo de la envolvente.

    Un fondo empieza en su TL y sale hacia fuera de la envolvente; lo que cae dentro (platos y bandejas interiores de
    una columna, que también son chapas coaxiales con puntos en el eje) no es un fondo. La profundidad tiene que ser
    positiva y no pasar de 0,6·D (un fondo semiesférico mide D/2). Si no se cumple, el fondo queda sin medir en lugar
    de dar un error de metros.
    """
    if rec.s_btl is None or rec.s_ttl is None:
        return
    tol = max(0.05 * r_main, 20.0)
    d_max = 0.6 * (rec.shell_diameter or 2 * r_main)

    def depth(cands: list[Part], value) -> float | None:
        ds = [d for d in (value(p) for p in cands) if 0 < d <= d_max]
        return round(max(ds), 2) if ds else None

    bottom = [p for p in heads if p.s_max <= rec.s_btl + tol and p.s_min < rec.s_btl]
    top = [p for p in heads if p.s_min >= rec.s_ttl - tol and p.s_max > rec.s_ttl]
    rec.head_depth_bottom = depth(bottom, lambda p: rec.s_btl - p.s_min)
    rec.head_depth_top = depth(top, lambda p: p.s_max - rec.s_ttl)
    for name, v, cands in (("inferior", rec.head_depth_bottom, bottom), ("superior", rec.head_depth_top, top)):
        if v is None and heads:
            rec.warnings.append(f"fondo {name} no identificado en el extremo de la envolvente"
                                + (f" ({len(cands)} candidato(s) con profundidad imposible)" if cands else ""))


def _fused_profile(rec: Recovered, body: list[Part], ax: np.ndarray, center: np.ndarray) -> None:
    pts = np.vstack([trimesh.sample.sample_surface(p.mesh, 20000, seed=3)[0] for p in body])
    s, r = _radial(pts, ax, center)
    bins = np.linspace(s.min(), s.max(), 401)
    idx = np.clip(np.digitize(s, bins) - 1, 0, 399)
    prof = np.array([np.percentile(r[idx == i], 50) if np.any(idx == i) else 0 for i in range(400)])
    R = np.percentile(prof[prof > 0], 75)
    flat = np.abs(prof - R) < 0.005 * R
    best, cur, start, bs = 0, 0, 0, 0
    for i, f in enumerate(flat):
        cur = cur + 1 if f else 0
        if cur == 1:
            start = i
        if cur > best:
            best, bs = cur, start
    rec.shell_diameter = round(2 * R, 2)
    rec.s_btl = round(float(bins[bs]), 2)
    rec.s_ttl = round(float(bins[bs + best]), 2)
    rec.tangent_length = round(rec.s_ttl - rec.s_btl, 2)
    rec.runs = [ShellRun(diameter=rec.shell_diameter, s_start=rec.s_btl, s_end=rec.s_ttl)]
    rec.warnings.append("malla fundida: tramos por perfil radial (el faldón puede confundirse con la envolvente)")


def _chain_courses(cyl: list[Part], rel_tol: float = 0.015, gap: float = 120.0) -> list[list[Part]]:
    """Agrupa piezas cilíndricas coaxiales contiguas y de igual diámetro (virolas de un mismo tramo)."""
    chains: list[list[Part]] = []
    for p in sorted(cyl, key=lambda q: q.s_min):
        for ch in chains:
            last = ch[-1]
            if abs(p.r_max - last.r_max) <= rel_tol * last.r_max and -gap <= p.s_min - last.s_max <= gap:
                ch.append(p)
                break
        else:
            chains.append([p])
    return chains


def _cluster(parts: list[Part], gap: float = 5.0) -> list[list[Part]]:
    """Agrupa las piezas cuyas cajas se tocan (con holgura ``gap``), por unión de conjuntos.

    Cada pieza se compara con todas las siguientes de una vez, con numpy. Los IFC de referencia de Tekla traen de
    6 000 a 12 000 piezas: el doble bucle en Python (50-76 millones de pares) tardaba minutos en local y más de 15 min
    en el clúster, y dejaba colgadas las órdenes de ``ops.ifc_jobs`` con IFC de referencia. Las uniones se hacen en
    el mismo orden que antes (i y luego j crecientes), así que los grupos y su orden no cambian.
    """
    n = len(parts)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    b = np.array([p.mesh.bounds for p in parts]) if parts else np.zeros((0, 2, 3))
    lo, hi = b[:, 0], b[:, 1]
    for i in range(n - 1):
        touch = np.all((lo[i] - gap <= hi[i + 1:]) & (lo[i + 1:] - gap <= hi[i]), axis=1)
        for j in np.flatnonzero(touch) + (i + 1):
            parent[find(i)] = find(int(j))
    groups: dict[int, list[Part]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(parts[i])
    return list(groups.values())


def _nozzle_from_points(pts: np.ndarray, ax: np.ndarray, center: np.ndarray, rec: Recovered,
                        R_main: float) -> RecoveredNozzle | None:
    s, r = _radial(pts, ax, center)
    c = pts.mean(axis=0)
    sc, rc = _radial(c[None, :], ax, center)
    beyond_top = rec.s_ttl is not None and sc[0] > rec.s_ttl and rc[0] < 0.85 * R_main
    beyond_bot = rec.s_btl is not None and sc[0] < rec.s_btl and rc[0] < 0.85 * R_main
    if beyond_top or beyond_bot:
        d = ax * (1.0 if beyond_top else -1.0)
        kind = "axial"
    else:
        radial = c - ax * (c @ ax) - (center - ax * (center @ ax))
        nr = np.linalg.norm(radial)
        if nr < 1e-6:
            return None
        d = radial / nr
        kind = "radial"
        # refinar: eje de la boquilla = recta entre el centro del anillo de arranque y el de la cara
        for _ in range(3):
            pj = pts @ d
            span = pj.max() - pj.min()
            ring_face = pts[pj >= pj.max() - max(1.0, 0.02 * span)].mean(axis=0)
            ring_root = pts[pj <= pj.min() + max(1.0, 0.02 * span)].mean(axis=0)
            dv = ring_face - ring_root
            if np.linalg.norm(dv) < 1e-6:
                break
            d = dv / np.linalg.norm(dv)
        radial_u = radial / nr
        if np.degrees(np.arccos(np.clip(d @ radial_u, -1, 1))) < 1.0:
            d = radial_u
        elif abs(d @ ax) > 0.999:
            kind = "axial"
        else:
            kind = "other" if np.degrees(np.arccos(np.clip(d @ radial_u, -1, 1))) > 5 else "radial"
    proj = pts @ d
    face_pts = pts[proj >= proj.max() - 0.2]
    face = face_pts.mean(axis=0)
    # el centro de la cara está en el eje de la boquilla: usar el centro del círculo de la cara
    lat = face_pts - np.outer(face_pts @ d, d)
    face_center_lat = (lat.max(axis=0) + lat.min(axis=0)) / 2
    face = face_center_lat + d * (face @ d)
    rel = pts - face
    dist_line = np.linalg.norm(rel - np.outer(rel @ d, d), axis=1)
    diam = 2 * float(dist_line.max())
    sf, rf = _radial(face[None, :], ax, center)
    orient = None
    if rec.axis == "z":
        orient = float(round(float(np.degrees(np.arctan2(d[0], d[1]))), 6) % 360) if kind != "axial" else None
    return RecoveredNozzle(position=face.round(2).tolist(), direction=np.round(d, 6).tolist(),
                           flange_diameter=round(diam, 2), elevation=round(float(sf[0]), 2),
                           orientation_deg=None if orient is None else round(orient, 3),
                           radial_distance=round(float(rf[0]), 2), kind=kind)

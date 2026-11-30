"""Comparación de nuestra malla con la de referencia: error por parámetro, boquillas emparejadas, IoU, Chamfer,
diagnóstico por simetrías y la nota de fidelidad (0-100) con la que decide G11.

Viene de hack-tc03: ``ga2model/compare/mesh_compare.py`` (bloque «Métricas» y ``compare``).
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import trimesh
from scipy.optimize import linear_sum_assignment

from ..lectura import ElementMesh, iter_meshes
from .modelos import Comparison, NozzleMatch, ParamError, RecoveredNozzle
from .recuperar import recover


def _err(name: str, a: float | None, b: float | None) -> ParamError:
    if a is None or b is None:
        return ParamError(name=name, ours=a, ref=b, error_mm=None, error_pct=None)
    return ParamError(name=name, ours=round(a, 2), ref=round(b, 2), error_mm=round(a - b, 2),
                      error_pct=round(100 * (a - b) / b, 3) if abs(b) > 1e-9 else None)


def match_nozzles(ours: list[RecoveredNozzle], ref: list[RecoveredNozzle], gate_mm: float = 750.0,
                  offset: np.ndarray | None = None, transform: np.ndarray | None = None) -> tuple[list[NozzleMatch],
                                                                                            list[int], list[int]]:
    if not ours or not ref:
        return [], list(range(len(ours))), list(range(len(ref)))
    po = np.array([n.position for n in ours], float)
    do = np.array([n.direction for n in ours], float)
    if transform is not None:
        po = po @ transform[:3, :3].T + transform[:3, 3]
        do = do @ transform[:3, :3].T
    if offset is not None:
        po = po + offset
    pr = np.array([n.position for n in ref], float)
    dr = np.array([n.direction for n in ref], float)
    cost = np.linalg.norm(po[:, None, :] - pr[None, :, :], axis=2)
    ang = np.degrees(np.arccos(np.clip(do @ dr.T, -1, 1)))
    big = cost + 2.0 * ang  # penaliza direcciones opuestas
    ri, ci = linear_sum_assignment(big)
    matches, used_o, used_r = [], set(), set()
    for i, j in zip(ri, ci):
        if cost[i, j] > gate_mm:
            continue
        oo, rr = ours[i].orientation_deg, ref[j].orientation_deg
        od = None if oo is None or rr is None else abs((oo - rr + 180) % 360 - 180)
        matches.append(NozzleMatch(ours=int(i), ref=int(j), position_error_mm=round(float(cost[i, j]), 2),
                                   angle_error_deg=round(float(ang[i, j]), 3),
                                   flange_diameter_error_mm=round(ours[i].flange_diameter - ref[j].flange_diameter, 2),
                                   elevation_error_mm=round(ours[i].elevation - ref[j].elevation, 2),
                                   orientation_error_deg=None if od is None else round(od, 3)))
        used_o.add(int(i))
        used_r.add(int(j))
    return matches, [i for i in range(len(ours)) if i not in used_o], [j for j in range(len(ref)) if j not in used_r]


def voxel_iou(a: trimesh.Trimesh, b: trimesh.Trimesh, pitch: float | None = None) -> float:
    ext = max(np.ptp(np.vstack([a.bounds, b.bounds]), axis=0))
    pitch = pitch or ext / 64.0

    def cells(m: trimesh.Trimesh) -> set[tuple[int, int, int]]:
        vox = m.voxelized(pitch).fill()
        pts = vox.points
        return set(map(tuple, np.round(pts / pitch).astype(np.int64)))

    ca, cb = cells(a), cells(b)
    if not ca and not cb:
        return 1.0
    return len(ca & cb) / len(ca | cb)


def chamfer(a: trimesh.Trimesh, b: trimesh.Trimesh, n: int = 6000, seed: int = 0) -> tuple[float, float]:
    """Distancia de Chamfer simétrica punto→superficie (no punto→punto), en mm.

    Con mallas idénticas da 0. Devuelve (media, percentil 95 de Hausdorff).
    """
    pa, _ = trimesh.sample.sample_surface(a, n, seed=seed)
    pb, _ = trimesh.sample.sample_surface(b, n, seed=seed + 1)
    _, da, _ = trimesh.proximity.closest_point(b, pa)
    _, db, _ = trimesh.proximity.closest_point(a, pb)
    return float((da.mean() + db.mean()) / 2), float(max(np.percentile(da, 95), np.percentile(db, 95)))


def _symmetries(axis: str) -> list[tuple[str, np.ndarray]]:
    """Giros de 90° alrededor del eje y espejos (convenciones de ángulo)."""
    out = []
    ai = "xyz".index(axis)
    others = [i for i in range(3) if i != ai]
    for k in range(4):
        for mirror in (False, True):
            m = np.eye(4)
            th = math.radians(90 * k)
            rot = np.eye(3)
            i, j = others
            rot[i, i], rot[i, j], rot[j, i], rot[j, j] = math.cos(th), -math.sin(th), math.sin(th), math.cos(th)
            if mirror:
                ref = np.eye(3)
                ref[i, i] = -1
                rot = rot @ ref
            m[:3, :3] = rot
            label = (f"giro {90 * k}°" if k else "") + (" + espejo" if mirror and k else ("espejo" if mirror else ""))
            out.append((label or "identidad", m))
    return out


def compare(ours: str | Path | list[ElementMesh], ref: str | Path | list[ElementMesh], *, name: str | None = None,
            iou_pitch: float | None = None, with_volume: bool = True) -> Comparison:
    eo = ours if isinstance(ours, list) else iter_meshes(ours)
    er = ref if isinstance(ref, list) else iter_meshes(ref)
    ro, rr = recover(eo), recover(er)
    ai = "xyz".index(rr.axis)
    params = [
        _err("Diámetro de envolvente", ro.shell_diameter, rr.shell_diameter),
        _err("Longitud entre tangentes", ro.tangent_length, rr.tangent_length),
        _err("Fondo inferior (profundidad)", ro.head_depth_bottom, rr.head_depth_bottom),
        _err("Fondo superior (profundidad)", ro.head_depth_top, rr.head_depth_top),
        _err("Altura/longitud total", ro.overall_max[ai] - ro.overall_min[ai], rr.overall_max[ai] - rr.overall_min[ai]),
        _err("Cota de la TL inferior", ro.s_btl, rr.s_btl),
        _err("Cota de la base", ro.overall_min[ai], rr.overall_min[ai]),
    ]
    matches, uo, ur = match_nozzles(ro.nozzles, rr.nozzles)
    comp = Comparison(name=name, ours=ro, ref=rr, params=params, nozzle_matches=matches, nozzles_unmatched_ours=uo,
                      nozzles_unmatched_ref=ur)
    mo = trimesh.util.concatenate([e.mesh for e in eo])
    mr = trimesh.util.concatenate([e.mesh for e in er])
    if with_volume:
        try:
            comp.iou = voxel_iou(mo, mr, iou_pitch)
        except Exception as exc:  # pragma: no cover
            comp.diagnosis.append(f"IoU no calculable: {exc!r}")
        comp.chamfer_mean_mm, comp.hausdorff95_mm = chamfer(mo, mr)

    # diagnóstico: alinear origen y probar simetrías
    raw = np.mean([m.position_error_mm for m in matches]) if matches else math.inf
    offset = np.zeros(3)
    if ro.s_btl is not None and rr.s_btl is not None:
        offset[ai] = rr.s_btl - ro.s_btl
    offset[[i for i in range(3) if i != ai]] = (np.array(rr.axis_point) - np.array(ro.axis_point))[
        [i for i in range(3) if i != ai]]
    m2, _, _ = match_nozzles(ro.nozzles, rr.nozzles, offset=offset)
    aligned = np.mean([m.position_error_mm for m in m2]) if m2 else math.inf
    comp.aligned = {"offset_mm": offset.round(2).tolist(), "nozzle_pos_mean_mm": None if not m2 else round(aligned, 2),
                    "matched": len(m2)}
    if abs(offset[ai]) > 5 and aligned < 0.5 * raw:
        comp.diagnosis.append(f"Convención de origen: desplazar {offset[ai]:+.0f} mm en el eje reduce el error medio "
                              f"de boquillas de {raw:.0f} a {aligned:.0f} mm (revisar datum de elevaciones)")
    base_n = max(len(matches), len(m2))
    base_e = min(raw, aligned)
    best = ("identidad", base_e, base_n)
    for label, T in _symmetries(rr.axis)[1:]:
        c = np.array(rr.axis_point)
        T2 = np.eye(4)
        T2[:3, :3] = T[:3, :3]
        T2[:3, 3] = c - T[:3, :3] @ c
        m3, _, _ = match_nozzles(ro.nozzles, rr.nozzles, offset=offset, transform=T2)
        e = float(np.mean([m.position_error_mm for m in m3])) if m3 else math.inf
        if len(m3) > best[2] or (len(m3) == best[2] and e < 0.5 * best[1]):
            best = (label, e, len(m3))
    if best[0] != "identidad":
        comp.diagnosis.append(f"Convención de orientación: aplicar «{best[0]}» empareja {best[2]} boquillas "
                              f"(antes {base_n}) con error medio {best[1]:.0f} mm (revisar 0° del plano y sentido "
                              f"horario/antihorario)")
    for p in params:
        if p.error_pct is not None and abs(p.error_pct) > 2 and p.name.startswith(("Diámetro", "Longitud")):
            comp.diagnosis.append(f"{p.name}: {p.error_mm:+.0f} mm ({p.error_pct:+.1f} %) — revisar lectura o familia")
    comp.score = fidelity_score(comp)
    return comp


def fidelity_score(c: Comparison) -> float:
    """Nota 0–100 de fidelidad geométrica (nuestro sustituto de la métrica del jurado).

    40 % parámetros principales (error relativo), 40 % boquillas (posición y
    hallazgo), 20 % IoU volumétrico. Pesos editables; se informa siempre junto
    a las métricas en bruto.
    """
    pe = [min(abs(p.error_pct), 20.0) for p in c.params[:2] if p.error_pct is not None]
    s_par = 1.0 - (np.mean(pe) / 20.0 if pe else 1.0)
    if c.ref.nozzles:
        pos = [min(m.position_error_mm, 200.0) / 200.0 for m in c.nozzle_matches]
        s_noz = c.nozzle_recall * (1.0 - (np.mean(pos) if pos else 1.0)) * min(1.0, c.nozzle_precision + 0.2)
    else:
        s_noz = 1.0 if not c.ours.nozzles else 0.5
    s_iou = c.iou if c.iou is not None else 0.0
    return float(100 * (0.4 * s_par + 0.4 * s_noz + 0.2 * s_iou))

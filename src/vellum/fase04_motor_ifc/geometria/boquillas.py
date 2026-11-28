"""Boquillas: cuello + cubo + brida WN con las tablas ASME B16.5 / B36.10M cuando el plano solo da tamaño y clase.

Lo que importa es la **posición de la cara de brida**, que es donde se coloca el puerto IFC. Aquí van también las
piezas comunes a todas las familias: tamaño y clase resueltos, marcas únicas, sentido del flujo, equipo conectado
y la cota de un fondo a un radio dado (para colocar boquillas en fondos).

Viene de hack-tc03: ``ga2model/geometry/families.py`` (bloque «Boquillas», ``_head_z_at`` y ``_head_radius_at``).
"""
from __future__ import annotations

import re
from typing import Any

import numpy as np

from vellum.core.contrato import esquema as S
from vellum.core.normas import bridas as FL
from vellum.core.normas import tuberia as PIPE
from vellum.core.normas.fondos import HeadProfile

from .piezas import _Ctx
from .primitivas import Cylinder, Revolved, Solid, frame


def _unit(v: Any, fallback: tuple[float, float, float] = (0.0, 0.0, 1.0)) -> np.ndarray:
    arr = np.asarray(v, dtype=float)
    nrm = float(np.linalg.norm(arr)) if arr.shape == (3,) and np.all(np.isfinite(arr)) else 0.0
    if nrm < 1e-9:
        arr = np.asarray(fallback, dtype=float)
        nrm = float(np.linalg.norm(arr))
    return arr / nrm


def _safe_pipe_od(nps: float) -> float:
    try:
        return PIPE.pipe_od(nps)
    except KeyError:
        return max(float(nps) * 25.4, 15.0)


def _safe_wall_thickness(nps: float, schedule: str | None) -> float:
    try:
        return PIPE.wall_thickness(nps, schedule)
    except KeyError:
        sch = (schedule or "STD").upper().replace("SCH", "").replace(".", "").strip()
        return 12.70 if sch in ("XS", "80") else 9.53


def _resolve_nozzle_nps(n: S.Nozzle) -> tuple[float | None, str | None]:
    if n.size.value is None or float(n.size.value) <= 0:
        return None, None
    val = float(n.size.value)
    sysname = (n.size_system.value or "NPS").upper()
    if sysname == "DN" or (n.size.unit or "").lower() == "mm":
        try:
            return PIPE.dn_to_nps(int(round(val))), None
        except KeyError:
            return round(val / 25.4, 3), f"DN{val:g} no estándar extrapolado"
    try:
        return PIPE._norm_nps(val), None
    except KeyError:
        return val, f"NPS {val:g} no estándar extrapolado"


def _nozzle_nps(n: S.Nozzle) -> float | None:
    return _resolve_nozzle_nps(n)[0]


def _unique_nozzle_marks(nozzles: list[S.Nozzle], ctx: _Ctx) -> list[tuple[S.Nozzle, str]]:
    seen: dict[str, int] = {}
    out: list[tuple[S.Nozzle, str]] = []
    for idx, n in enumerate(nozzles, start=1):
        base = (n.key or "").strip() or f"N{idx}"
        count = seen.get(base, 0) + 1
        seen[base] = count
        if count == 1:
            out.append((n, base))
        else:
            unique = f"{base}#{count}"
            ctx.warnings.append(f"Marca de boquilla duplicada '{base}'; renombrada internamente a '{unique}'")
            out.append((n, unique))
    return out


def _flow(service: str | None) -> str:
    s = (service or "").lower()
    if any(k in s for k in ("inlet", "entrada", "feed", "alimenta", "suction", "aspira", "return")):
        return "SINK"
    if any(k in s for k in ("outlet", "salida", "discharge", "impuls", "drain", "drenaje", "vent", "venteo",
                            "psv", "relief")):
        return "SOURCE"
    return "SOURCEANDSINK"


_TAG_RE = re.compile(r"\b(?:[A-Z]{1,4}-[A-Z0-9]{1,4}-[A-Z0-9/]{2,}|[A-Z]{1,3}-\d{2,4}[A-Z0-9/]*)\b")


def _connected_tag(service: str | None, own_tag: str | None = None) -> str | None:
    if not service:
        return None
    own = (own_tag or "").strip().upper()
    tags = [m.group(0) for m in _TAG_RE.finditer(service.upper()) if m.group(0) != own]
    return "; ".join(dict.fromkeys(tags)) if tags else None


def nozzle_solids(face: np.ndarray, direction: np.ndarray, neck_start: np.ndarray, nps: float, rating: int,
                  schedule: str | None = None, neck_od: float | None = None,
                  flange_type: str | None = None) -> tuple[list[Solid], dict]:
    """Cuello + cubo + brida WN. La brida termina exactamente en ``face``."""
    fl = FL.flange(nps, rating, series=FL.detect_flange_series(flange_type))
    od = max(float(neck_od or _safe_pipe_od(nps)), 12.0)
    wt = max(1.5, min(_safe_wall_thickness(nps, schedule), od * 0.35))
    rid = max(od / 2 - wt, od / 2 * 0.6)
    d = _unit(direction)
    total = float(np.dot(face - neck_start, d))
    min_total = max(fl.thickness + 10.0, 20.0)
    if total < min_total:
        neck_start = face - d * min_total
        total = min_total
    tf = max(1.0, min(fl.thickness, total * 0.5))
    hub = max(0.0, min(max(fl.hub_length - fl.thickness, 0.0), max(total - tf, 0.0) * 0.6))
    neck_len = max(total - tf - hub, 1.0)
    hub_r0 = od / 2
    hub_r1 = max(hub_r0, min(fl.od / 2 * 0.75, od / 2 + max(8.0, 0.25 * od)))
    solids: list[Solid] = [
        Cylinder(placement=frame(neck_start, d), radius=od / 2, height=neck_len, inner_radius=rid),
    ]
    if hub > 1e-3:
        solids.append(
            Revolved(placement=frame(neck_start + d * neck_len, d),
                     profile=np.array([[rid, 0.0], [hub_r0, 0.0], [hub_r1, hub], [rid, hub]]))
        )
    solids.append(Cylinder(placement=frame(face - d * tf, d), radius=max(fl.od / 2, od / 2), height=tf, inner_radius=rid))
    props = {"FlangeOD_mm": round(fl.od, 1), "FlangeThickness_mm": round(fl.thickness, 1),
             "NeckOD_mm": round(od, 1), "NeckWall_mm": wt, "BoltCircle_mm": round(fl.bolt_circle, 1),
             "BoltCount": fl.bolt_count, "FlangeDimsEstimated": fl.estimated}
    return solids, props


def _default_projection(nps: float, rating: int) -> float:
    fl = FL.flange(nps, rating)
    return float(round(max(150.0, fl.hub_length + 100.0) / 10.0) * 10.0)


def _head_z_at(hp: HeadProfile, r: float) -> float:
    pts = np.abs(hp.points)
    order = np.argsort(pts[:, 0], kind="stable")
    return float(np.interp(min(r, pts[:, 0].max()), pts[order, 0], pts[order, 1]))


def _head_radius_at(hp: HeadProfile, dz: float) -> float:
    pts = np.abs(hp.points)
    order = np.argsort(pts[:, 1], kind="stable")
    return float(np.interp(dz, pts[order, 1], pts[order, 0]))

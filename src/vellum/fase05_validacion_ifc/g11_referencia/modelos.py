"""Estructuras del comparador IFC ↔ IFC por malla: piezas, parámetros recuperados, errores, boquillas emparejadas y
el resultado de la comparación.

El comparador no confía en clases ni en nombres (las herramientas de planta suelen exportar proxies con la malla
fundida): trabaja sobre triángulos en coordenadas de mundo (mm).

1. **Recupera parámetros** de cualquier malla de equipo (``recuperar``): eje principal, tramos de envolvente (diámetro
   y longitud), líneas de tangencia, profundidad de fondos, extensión total, soportes y boquillas (centro de la cara
   de brida, dirección y diámetro exterior de brida).
2. **Compara** nuestra malla con la de referencia (``comparar``): error por parámetro (mm y %), boquillas emparejadas
   por posición (Hungarian) con error de posición (mm) y ángulo (°), IoU volumétrico por vóxeles y distancia de
   Chamfer.
3. **Diagnostica** la causa de las discrepancias: si alinear el origen o probar las 8 simetrías del plano (giros de
   90° y espejo) reduce mucho el error, el problema es de convención y no de lectura.

Viene de hack-tc03: ``ga2model/compare/mesh_compare.py`` (bloque «Estructuras»).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import trimesh
from pydantic import BaseModel, Field


AXES = {"x": np.array([1.0, 0.0, 0.0]), "y": np.array([0.0, 1.0, 0.0]), "z": np.array([0.0, 0.0, 1.0])}


# --------------------------------------------------------------------------
# Estructuras
# --------------------------------------------------------------------------
@dataclass
class Part:
    """Componente conexo de malla."""

    mesh: trimesh.Trimesh
    source: str  # guid del elemento de origen
    s_min: float = 0.0
    s_max: float = 0.0
    r_max: float = 0.0
    r_center: float = 0.0  # distancia del centro de la pieza al eje
    coaxial: bool = False
    tapered: bool = False
    has_axis_points: bool = False


class RecoveredNozzle(BaseModel):
    position: list[float]  # centro de la cara de brida (mm, mundo)
    direction: list[float]
    flange_diameter: float
    elevation: float  # coordenada a lo largo del eje desde el origen del eje
    orientation_deg: float | None = None  # acimut desde +Y en sentido horario (verticales)
    radial_distance: float = 0.0
    kind: str = "radial"  # radial | axial | other
    sources: list[str] = Field(default_factory=list)


class ShellRun(BaseModel):
    diameter: float
    s_start: float
    s_end: float
    kind: str = "cylinder"  # cylinder | cone

    @property
    def length(self) -> float:
        return self.s_end - self.s_start


class Recovered(BaseModel):
    axis: str  # x | y | z
    axis_point: list[float]  # punto del eje (en el plano perpendicular)
    shell_diameter: float | None = None
    tangent_length: float | None = None
    s_btl: float | None = None
    s_ttl: float | None = None
    head_depth_bottom: float | None = None
    head_depth_top: float | None = None
    body_min: float = 0.0
    body_max: float = 0.0
    overall_min: list[float] = Field(default_factory=list)
    overall_max: list[float] = Field(default_factory=list)
    runs: list[ShellRun] = Field(default_factory=list)
    support_bottom: float | None = None
    nozzles: list[RecoveredNozzle] = Field(default_factory=list)
    n_parts: int = 0
    warnings: list[str] = Field(default_factory=list)

    @property
    def height(self) -> float:
        a = "xyz".index(self.axis)
        return self.overall_max[a] - self.overall_min[a]


class ParamError(BaseModel):
    name: str
    ours: float | None
    ref: float | None
    error_mm: float | None
    error_pct: float | None


class NozzleMatch(BaseModel):
    ours: int
    ref: int
    position_error_mm: float
    angle_error_deg: float
    flange_diameter_error_mm: float
    elevation_error_mm: float
    orientation_error_deg: float | None = None


class Comparison(BaseModel):
    name: str | None = None
    ours: Recovered
    ref: Recovered
    params: list[ParamError]
    nozzle_matches: list[NozzleMatch]
    nozzles_unmatched_ours: list[int]
    nozzles_unmatched_ref: list[int]
    iou: float | None = None
    chamfer_mean_mm: float | None = None
    hausdorff95_mm: float | None = None
    aligned: dict[str, Any] = Field(default_factory=dict)
    diagnosis: list[str] = Field(default_factory=list)
    score: float = 0.0

    @property
    def nozzle_recall(self) -> float:
        n = len(self.ref.nozzles)
        return len(self.nozzle_matches) / n if n else 1.0

    @property
    def nozzle_precision(self) -> float:
        n = len(self.ours.nozzles)
        return len(self.nozzle_matches) / n if n else 1.0

    def summary(self) -> dict[str, Any]:
        pe = [abs(p.error_pct) for p in self.params[:5] if p.error_pct is not None]
        npos = [m.position_error_mm for m in self.nozzle_matches]
        nang = [m.angle_error_deg for m in self.nozzle_matches]
        return {
            "name": self.name, "score": round(self.score, 2),
            "param_mape_pct": round(float(np.mean(pe)), 3) if pe else None,
            "nozzle_pos_mean_mm": round(float(np.mean(npos)), 2) if npos else None,
            "nozzle_pos_p95_mm": round(float(np.percentile(npos, 95)), 2) if npos else None,
            "nozzle_angle_mean_deg": round(float(np.mean(nang)), 3) if nang else None,
            "nozzle_recall": round(self.nozzle_recall, 3), "nozzle_precision": round(self.nozzle_precision, 3),
            "iou": None if self.iou is None else round(self.iou, 4),
            "chamfer_mean_mm": None if self.chamfer_mean_mm is None else round(self.chamfer_mean_mm, 2),
            "hausdorff95_mm": None if self.hausdorff95_mm is None else round(self.hausdorff95_mm, 2),
            "diagnosis": self.diagnosis,
        }

    def to_markdown(self) -> str:
        s = self.summary()
        lines = [f"### Comparación geométrica — {self.name or ''}", "",
                 f"**Nota: {s['score']:.1f}/100** · IoU {s['iou']} · Chamfer medio {s['chamfer_mean_mm']} mm · "
                 f"boquillas encontradas {len(self.nozzle_matches)}/{len(self.ref.nozzles)}", "",
                 "| Parámetro | Nuestro (mm) | Referencia (mm) | Error (mm) | Error (%) |", "|---|---:|---:|---:|---:|"]
        f = lambda v, d=1: "—" if v is None else f"{v:.{d}f}"  # noqa: E731
        for p in self.params:
            lines.append(f"| {p.name} | {f(p.ours)} | {f(p.ref)} | {f(p.error_mm)} | {f(p.error_pct, 2)} |")
        lines += ["", "| Boquilla (ref) | Posición (mm) | Ángulo (°) | Elevación (mm) | Ø brida (mm) |",
                  "|---|---:|---:|---:|---:|"]
        for m in self.nozzle_matches:
            lines.append(f"| #{m.ref} | {m.position_error_mm:.1f} | {m.angle_error_deg:.2f} | "
                         f"{m.elevation_error_mm:.1f} | {m.flange_diameter_error_mm:.1f} |")
        if self.diagnosis:
            lines += ["", "**Diagnóstico**"] + [f"- {d}" for d in self.diagnosis]
        return "\n".join(lines)

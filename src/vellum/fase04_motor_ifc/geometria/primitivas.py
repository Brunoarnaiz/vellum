"""Sólidos primitivos con colocación, convertibles a malla (trimesh) y a IFC.

Todas las medidas en mm. La colocación es una matriz 4×4 del sistema local del sólido al sistema del equipo. El
escritor IFC traduce cada primitiva a su entidad paramétrica (IfcExtrudedAreaSolid, IfcRevolvedAreaSolid); la malla
se usa para el inspector (G10), el comparador (G11) y el visor.

Viene de hack-tc03: ``ga2model/geometry/primitives.py``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import trimesh


SECTIONS = 48


def frame(origin=(0.0, 0.0, 0.0), z=(0.0, 0.0, 1.0), x=None) -> np.ndarray:
    """Matriz 4×4 con eje Z local = ``z`` y X local ⟂ Z (``x`` si se da)."""
    zv = np.asarray(z, float)
    zv = zv / np.linalg.norm(zv)
    if x is None:
        ref = np.array([0.0, 0.0, 1.0]) if abs(zv[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
        xv = ref - zv * np.dot(ref, zv)
    else:
        xv = np.asarray(x, float) - zv * np.dot(np.asarray(x, float), zv)
    xv = xv / np.linalg.norm(xv)
    yv = np.cross(zv, xv)
    m = np.eye(4)
    m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = xv, yv, zv, origin
    return m


def translate(dx=0.0, dy=0.0, dz=0.0) -> np.ndarray:
    m = np.eye(4)
    m[:3, 3] = (dx, dy, dz)
    return m


@dataclass
class Solid:
    placement: np.ndarray = field(default_factory=lambda: np.eye(4))

    def local_mesh(self) -> trimesh.Trimesh:  # pragma: no cover - abstracto
        raise NotImplementedError

    def mesh(self) -> trimesh.Trimesh:
        m = self.local_mesh()
        m.apply_transform(self.placement)
        return m


@dataclass
class Revolved(Solid):
    """Sólido de revolución alrededor del Z local. ``profile`` (r, z) abierto o cerrado.

    El perfil se cierra contra el eje: empieza y acaba en r = 0 si hace falta.
    """

    profile: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))

    def closed_profile(self) -> np.ndarray:
        p = np.asarray(self.profile, float)
        if p[0, 0] > 1e-9:
            p = np.vstack([[0.0, p[0, 1]], p])
        if p[-1, 0] > 1e-9:
            p = np.vstack([p, [0.0, p[-1, 1]]])
        # quitar puntos repetidos consecutivos
        keep = np.r_[True, np.any(np.abs(np.diff(p, axis=0)) > 1e-9, axis=1)]
        return p[keep]

    def local_mesh(self) -> trimesh.Trimesh:
        p = self.closed_profile()
        # trimesh.revolve gira la polilínea 2D alrededor del eje Y 2D -> Z 3D
        m = trimesh.creation.revolve(p, sections=SECTIONS)
        if m.volume < 0:
            m.invert()
        return m

    def volume(self) -> float:
        from vellum.core.normas.fondos import revolved_volume

        return revolved_volume(np.asarray(self.profile, float))


@dataclass
class Cylinder(Solid):
    """Cilindro (o tubo si ``inner_radius`` > 0) de z = 0 a z = height en local."""

    radius: float = 1.0
    height: float = 1.0
    inner_radius: float = 0.0

    def local_mesh(self) -> trimesh.Trimesh:
        if self.inner_radius > 0:
            m = trimesh.creation.annulus(r_min=self.inner_radius, r_max=self.radius, height=self.height,
                                         sections=SECTIONS)
        else:
            m = trimesh.creation.cylinder(radius=self.radius, height=self.height, sections=SECTIONS)
        m.apply_translation((0, 0, self.height / 2))
        return m

    def volume(self) -> float:
        return math.pi * (self.radius ** 2 - self.inner_radius ** 2) * self.height


@dataclass
class Extrusion(Solid):
    """Polígono 2D (XY local) extruido ``depth`` en +Z local."""

    polygon: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))
    depth: float = 1.0
    holes: list[np.ndarray] = field(default_factory=list)

    def local_mesh(self) -> trimesh.Trimesh:
        from shapely.geometry import Polygon

        poly = Polygon(self.polygon, holes=[h for h in self.holes] or None)
        if not poly.is_valid:
            poly = poly.buffer(0)
        m = trimesh.creation.extrude_polygon(poly, self.depth)
        return m

    def volume(self) -> float:
        from shapely.geometry import Polygon

        return Polygon(self.polygon, holes=self.holes or None).area * self.depth


def box(lx: float, ly: float, lz: float, placement: np.ndarray | None = None) -> Extrusion:
    """Caja con base centrada en el origen local (x, y) y de z = 0 a lz."""
    poly = np.array([[-lx / 2, -ly / 2], [lx / 2, -ly / 2], [lx / 2, ly / 2], [-lx / 2, ly / 2]])
    return Extrusion(placement=placement if placement is not None else np.eye(4), polygon=poly, depth=lz)


def frustum(r0: float, r1: float, h: float, placement: np.ndarray | None = None) -> Revolved:
    return Revolved(placement=placement if placement is not None else np.eye(4),
                    profile=np.array([[r0, 0.0], [r1, h]]))


def merge(solids: list[Solid]) -> trimesh.Trimesh:
    meshes = [s.mesh() for s in solids]
    return trimesh.util.concatenate(meshes) if len(meshes) > 1 else meshes[0]

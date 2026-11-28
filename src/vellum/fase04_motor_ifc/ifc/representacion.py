"""Geometría del IFC: colocaciones, estilos y representación de cada pieza, paramétrica (IfcExtrudedAreaSolid,
IfcRevolvedAreaSolid) o teselada (IfcTriangulatedFaceSet), y el eje de conexión de cada puerto.

Es la parte de geometría de ``IfcWriter``; la clase se compone en ``escritor``.
Viene de hack-tc03: ``ga2model/ifc/writer.py`` (bloques «util» y «geometría» de ``IfcWriter``).
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from ..geometria import Component, Cylinder, Extrusion, Revolved, Solid


class _Representacion:
    """Métodos de geometría de ``IfcWriter``. Usa ``self.f`` (el fichero), ``self.geometry``, ``self.body``,
    ``self.axis`` y ``self._styles``, que pone ``IfcWriter.build``."""


    # ------------------------------------------------------------------ util
    def _pt(self, p) -> Any:
        return self.f.createIfcCartesianPoint([float(round(x, 6)) + 0.0 for x in p])

    def _dir(self, d) -> Any:
        v = np.asarray(d, float)
        nrm = float(np.linalg.norm(v))
        if nrm < 1e-9 or not np.all(np.isfinite(v)):
            v = np.array([0.0, 0.0, 1.0])
        else:
            v = v / nrm
        return self.f.createIfcDirection([float(round(x, 12)) + 0.0 for x in v])

    def _a2p(self, m: np.ndarray) -> Any:
        return self.f.createIfcAxis2Placement3D(self._pt(m[:3, 3]), self._dir(m[:3, 2]), self._dir(m[:3, 0]))

    def _local_placement(self, m: np.ndarray, rel_to=None) -> Any:
        return self.f.createIfcLocalPlacement(rel_to, self._a2p(m))

    def _style(self, key: str, rgb, transparency: float = 0.0) -> Any:
        t = round(float(transparency), 3)
        ckey = (key, t)
        if ckey not in self._styles:
            col = self.f.createIfcColourRgb(None, *[float(c) for c in rgb])
            shading = self.f.createIfcSurfaceStyleShading(col, t)
            self._styles[ckey] = self.f.createIfcSurfaceStyle(f"{key}:{t}" if t > 0 else key, "BOTH", [shading])
        return self._styles[ckey]

    # ------------------------------------------------------------- geometría
    def _items(self, solids: list[Solid], inv: np.ndarray) -> tuple[list[Any], str]:
        f = self.f
        items = []
        if self.geometry == "tessellated":
            for s in solids:
                mesh = s.mesh()
                v = (inv @ np.c_[mesh.vertices, np.ones(len(mesh.vertices))].T).T[:, :3]
                pl = f.createIfcCartesianPointList3D([[float(round(x, 4)) for x in row] for row in v])
                items.append(f.createIfcTriangulatedFaceSet(pl, None, True,
                                                            [[int(i) + 1 for i in tri] for tri in mesh.faces], None))
            return items, "Tessellation"
        for s in solids:
            m = inv @ s.placement
            if isinstance(s, Cylinder):
                if s.inner_radius > 0:
                    prof = f.createIfcCircleHollowProfileDef("AREA", None, None, float(s.radius),
                                                             float(s.radius - s.inner_radius))
                else:
                    prof = f.createIfcCircleProfileDef("AREA", None, None, float(s.radius))
                items.append(f.createIfcExtrudedAreaSolid(prof, self._a2p(m), self._dir((0, 0, 1)),
                                                          float(s.height)))
            elif isinstance(s, Extrusion):
                outer = self._polyline(s.polygon)
                if s.holes:
                    prof = f.createIfcArbitraryProfileDefWithVoids("AREA", None, outer,
                                                                   [self._polyline(h) for h in s.holes])
                else:
                    prof = f.createIfcArbitraryClosedProfileDef("AREA", None, outer)
                items.append(f.createIfcExtrudedAreaSolid(prof, self._a2p(m), self._dir((0, 0, 1)),
                                                          float(s.depth)))
            elif isinstance(s, Revolved):
                pts = s.closed_profile()
                prof = f.createIfcArbitraryClosedProfileDef("AREA", None, self._polyline(pts))
                rot = np.eye(4)
                rot[:3, 0], rot[:3, 1], rot[:3, 2] = (1, 0, 0), (0, 0, 1), (0, -1, 0)
                axis = f.createIfcAxis1Placement(self._pt((0.0, 0.0, 0.0)), self._dir((0, 1, 0)))
                items.append(f.createIfcRevolvedAreaSolid(prof, self._a2p(m @ rot), axis, 2 * math.pi))
            else:  # pragma: no cover
                raise TypeError(type(s))
        return items, "SweptSolid"

    def _polyline(self, pts: np.ndarray) -> Any:
        p = [self.f.createIfcCartesianPoint([float(round(x, 6)) + 0.0 for x in xy]) for xy in np.asarray(pts)]
        return self.f.createIfcPolyline(p + [p[0]])

    def _representation(self, comp: Component, inv: np.ndarray, *,
                        style_key: str | None = None, color: tuple[float, float, float] | None = None,
                        transparency: float = 0.0) -> Any:
        items, rtype = self._items(comp.solids, inv)
        style = self._style(style_key or comp.kind, color or comp.color, transparency=transparency)
        for it in items:
            self.f.createIfcStyledItem(it, [style], None)
        shape = self.f.createIfcShapeRepresentation(self.body, "Body", rtype, items)
        return self.f.createIfcProductDefinitionShape(None, None, [shape])

    def _port_axis_representation(self, stub_mm: float) -> Any:
        """Línea de eje de conexión 3D (Curve3D) saliente desde la cara de brida (+Z del puerto)."""
        p0 = self._pt((0.0, 0.0, 0.0))
        p1 = self._pt((0.0, 0.0, float(stub_mm)))
        line = self.f.createIfcPolyline([p0, p1])
        shape = self.f.createIfcShapeRepresentation(self.axis, "Axis", "Curve3D", [line])
        return self.f.createIfcProductDefinitionShape(None, None, [shape])

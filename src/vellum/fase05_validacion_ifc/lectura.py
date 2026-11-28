"""Lectura de cualquier IFC a mallas por elemento, en coordenadas de mundo y mm.

``ifcopenshell.geom`` devuelve metros aunque el fichero esté en mm: aquí se pasa siempre a mm. Independiente de las
clases IFC: sirve igual para nuestro IFC que para un IFC de referencia exportado por una herramienta de planta (proxies
con malla fundida incluidos). La usan los cuatro controles: G08 (todo se tesela), G10 (mide la malla) y G11 (compara).

Viene de hack-tc03: ``ga2model/ifc/reader.py``.
"""

from __future__ import annotations

import multiprocessing
from dataclasses import dataclass, field
from pathlib import Path

import ifcopenshell
import ifcopenshell.geom
import numpy as np
import trimesh


@dataclass
class ElementMesh:
    guid: str
    ifc_class: str
    name: str | None
    tag: str | None
    object_type: str | None
    mesh: trimesh.Trimesh  # mm, mundo
    color: tuple[float, float, float] | None = None
    props: dict = field(default_factory=dict)


def open_ifc(source: str | Path | ifcopenshell.file) -> ifcopenshell.file:
    if isinstance(source, ifcopenshell.file):
        return source
    return ifcopenshell.open(str(source))


def _length_scale(ifc: ifcopenshell.file) -> float:
    """El iterador devuelve metros: factor a mm."""
    return 1000.0


def iter_meshes(source: str | Path | ifcopenshell.file, *, include_ports: bool = False,
                with_props: bool = False, threads: int | None = None) -> list[ElementMesh]:
    ifc = open_ifc(source)
    s = ifcopenshell.geom.settings()
    s.set("use-world-coords", True)
    s.set("weld-vertices", False)
    try:
        s.set("apply-default-materials", True)
    except Exception:  # pragma: no cover - según versión
        pass
    k = _length_scale(ifc)
    out: list[ElementMesh] = []
    n_threads = threads or max(1, min(4, multiprocessing.cpu_count()))
    it = ifcopenshell.geom.iterator(s, ifc, n_threads)
    if not it.initialize():
        return out
    while True:
        shape = it.get()
        el = ifc.by_id(shape.id)
        if include_ports or not el.is_a("IfcPort"):
            g = shape.geometry
            v = np.asarray(g.verts, dtype=float).reshape(-1, 3) * k
            fcs = np.asarray(g.faces, dtype=np.int64).reshape(-1, 3)
            if len(fcs):
                mesh = trimesh.Trimesh(v, fcs, process=False)
                color = None
                try:
                    mats = g.materials
                    if mats:
                        d = mats[0].diffuse
                        color = (float(d.r()), float(d.g()), float(d.b())) if hasattr(d, "r") else tuple(d)[:3]
                except Exception:  # pragma: no cover
                    color = None
                props = {}
                if with_props:
                    import ifcopenshell.util.element as ue

                    props = ue.get_psets(el)
                out.append(ElementMesh(el.GlobalId, el.is_a(), getattr(el, "Name", None), getattr(el, "Tag", None),
                                       getattr(el, "ObjectType", None), mesh, color, props))
        if not it.next():
            break
    return out


def merged_mesh(source: str | Path | ifcopenshell.file | list[ElementMesh]) -> trimesh.Trimesh:
    items = source if isinstance(source, list) else iter_meshes(source)
    return trimesh.util.concatenate([e.mesh for e in items])


def ports(source: str | Path | ifcopenshell.file) -> list[dict]:
    """Puertos (IfcDistributionPort) con posición y dirección en mundo (mm)."""
    import ifcopenshell.util.placement as up

    ifc = open_ifc(source)
    unit = _project_length_unit_mm(ifc)
    out = []
    for p in ifc.by_type("IfcDistributionPort"):
        if p.ObjectPlacement is None:
            continue
        m = up.get_local_placement(p.ObjectPlacement)
        out.append({"guid": p.GlobalId, "name": p.Name, "position": m[:3, 3] * unit,
                    "direction": m[:3, 2] / np.linalg.norm(m[:3, 2]), "flow": p.FlowDirection})
    return out


def _project_length_unit_mm(ifc: ifcopenshell.file) -> float:
    import ifcopenshell.util.unit as uu

    return uu.calculate_unit_scale(ifc) * 1000.0

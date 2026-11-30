"""G08 · El IFC carga sin errores y cumple el esquema.

Tres capas:

1. **Esquema** con ``ifcopenshell.validate`` (tipos, cardinalidades, enums y, opcionalmente, reglas EXPRESS).
2. **Comprobaciones propias**: unidades en mm, jerarquía Proyecto → Sitio → equipo → piezas, GUID únicos y
   deterministas, cada boquilla con su puerto en la cara de brida, pset de trazabilidad en cada elemento, toda la
   geometría se tesela y las mallas son cerradas.
3. **IDS** (G09), que ``validate_ifc`` ejecuta también salvo ``ids=False`` y deja en ``ValidationReport.ids``.

G08 pasa si no hay errores de esquema y ``ValidationReport.ok`` (``ok`` incluye el IDS cuando se ejecuta).

Viene de hack-tc03: ``ga2model/ifc/validate.py`` (sin la parte IDS, que está en ``g09_ids``).
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import ifcopenshell
import ifcopenshell.util.element as ue
import ifcopenshell.util.placement as up
import ifcopenshell.util.unit as uu
import numpy as np
from pydantic import BaseModel, Field

from vellum.core.contrato.guids import element_guid

from ..g09_ids.ids import run_ids
from ..lectura import ElementMesh, iter_meshes, open_ifc


class Check(BaseModel):
    name: str
    passed: bool
    severity: str = "error"  # error | warning
    detail: str = ""


class ValidationReport(BaseModel):
    file: str | None = None
    schema_name: str
    schema_errors: list[str] = Field(default_factory=list)
    checks: list[Check] = Field(default_factory=list)
    ids: dict[str, Any] | None = None
    stats: dict[str, Any] = Field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.schema_errors and all(c.passed or c.severity != "error" for c in self.checks) and (
            self.ids is None or self.ids.get("status", True))

    def to_markdown(self) -> str:
        lines = [f"### Validación IFC — {self.file or ''}", "",
                 f"* Esquema: **{self.schema_name}** — errores de esquema: **{len(self.schema_errors)}**"]
        if self.ids is not None:
            lines.append(f"* IDS de Vellum: **{'cumple' if self.ids.get('status') else 'NO cumple'}** "
                         f"({self.ids.get('passed', 0)}/{self.ids.get('total', 0)} especificaciones)")
        lines += ["", "| Comprobación | Resultado | Detalle |", "|---|---|---|"]
        for c in self.checks:
            res = "✅" if c.passed else ("⚠️" if c.severity == "warning" else "❌")
            lines.append(f"| {c.name} | {res} | {c.detail} |")
        for e in self.schema_errors[:20]:
            lines.append(f"\n- `{e}`")
        return "\n".join(lines)


def is_closed(mesh) -> bool:
    """Cerrada = cada arista la comparten un número par de triángulos.

    Admite uniones de sólidos que se tocan (aristas no-variedad con 4 caras),
    que ``trimesh.is_watertight`` rechaza aunque el volumen esté cerrado.
    """
    import trimesh

    m = trimesh.Trimesh(mesh.vertices, mesh.faces, process=False)
    m.merge_vertices(digits_vertex=3)
    m.update_faces(m.nondegenerate_faces(height=1e-6))
    if len(m.faces) == 0:
        return False
    e = np.sort(m.edges, axis=1)
    _, counts = np.unique(e, axis=0, return_counts=True)
    return bool(np.all(counts % 2 == 0))


def schema_errors(ifc: ifcopenshell.file, express_rules: bool = False) -> list[str]:
    import ifcopenshell.validate as v

    logger = v.json_logger()
    v.validate(ifc, logger, express_rules=express_rules)
    out = []
    for st in logger.statements:
        if st.get("level", "ERROR").upper() in ("ERROR", "CRITICAL"):
            out.append(str(st.get("message", st)))
    return out


def _check(report: ValidationReport, name: str, ok: bool, detail: str = "", severity: str = "error") -> None:
    report.checks.append(Check(name=name, passed=bool(ok), severity=severity, detail=detail))


def validate_ifc(source: str | Path | ifcopenshell.file, *, express_rules: bool = False, ids: bool = True,
                 ids_html: str | Path | None = None, geometry: bool = True,
                 meshes: list[ElementMesh] | None = None) -> ValidationReport:
    ifc = open_ifc(source)
    rep = ValidationReport(file=str(source) if not isinstance(source, ifcopenshell.file) else None,
                           schema_name=ifc.schema_identifier)
    rep.schema_errors = schema_errors(ifc, express_rules)

    # unidades
    scale = uu.calculate_unit_scale(ifc)
    _check(rep, "Unidad de longitud en mm", abs(scale - 0.001) < 1e-12, f"escala {scale}")

    # jerarquía
    projects = ifc.by_type("IfcProject")
    _check(rep, "Un único IfcProject", len(projects) == 1, str(len(projects)))
    sites = ifc.by_type("IfcSite")
    _check(rep, "IfcSite agregado al proyecto",
           bool(sites) and all(ue.get_aggregate(s) == projects[0] for s in sites) if projects else False)
    equipment = [e for e in ifc.by_type("IfcDistributionElement") if not e.is_a("IfcPipeFitting")
                 and not e.is_a("IfcElectricMotor") and ue.get_container(e) is not None]
    _check(rep, "Equipo contenido en el sitio", len(equipment) >= 1,
           ", ".join(f"{e.is_a()} {e.Name}" for e in equipment))
    parts = [p for e in equipment for p in ue.get_decomposition(e) if not p.is_a("IfcPort")]
    orphans = [e for e in ifc.by_type("IfcElement") if not e.is_a("IfcPort") and e not in equipment
               and ue.get_aggregate(e) is None and ue.get_container(e) is None]
    _check(rep, "Sin elementos huérfanos", not orphans, ", ".join(e.Name or e.GlobalId for e in orphans[:5]))

    # GUID
    guids = [r.GlobalId for r in ifc.by_type("IfcRoot")]
    counts = Counter(guids)
    dup = {g for g, cnt in counts.items() if cnt > 1}
    _check(rep, "GlobalId únicos", not dup, f"{len(guids)} entidades, {len(dup)} duplicados")
    det_bad = []
    for e in equipment:
        tag = e.Tag or e.Name
        if e.GlobalId != element_guid(tag, "EQUIPMENT"):
            det_bad.append(e.Name)
        for p in ue.get_decomposition(e):
            if not p.is_a("IfcPort") and p.Tag and p.GlobalId != element_guid(tag, p.Tag):
                det_bad.append(p.Name)
    _check(rep, "GlobalId deterministas (TAG + componente)", not det_bad, ", ".join(det_bad[:5]),
           severity="warning")

    # placement y representación
    no_rep = [e for e in parts + equipment if e not in equipment and e.Representation is None]
    _check(rep, "Toda pieza tiene geometría", not no_rep, ", ".join(e.Name for e in no_rep[:5]))
    no_pl = [e for e in ifc.by_type("IfcProduct") if e.ObjectPlacement is None and not e.is_a("IfcProject")]
    _check(rep, "Todo producto tiene colocación", not no_pl, ", ".join(e.Name or "" for e in no_pl[:5]))

    # boquillas y puertos
    nozzles = [p for p in parts if p.is_a("IfcPipeFitting") and (p.ObjectType or "") == "NOZZLE"]
    port_by_name = {}
    for e in equipment:
        for rel in getattr(e, "IsNestedBy", []) or []:
            for p in rel.RelatedObjects:
                if p.is_a("IfcDistributionPort"):
                    port_by_name[p.Name] = p
    missing, misplaced = [], []
    for n in nozzles:
        mark = (n.Tag or "").split(":", 1)[-1]
        p = port_by_name.get(mark)
        if p is None:
            missing.append(mark)
            continue
        mp = up.get_local_placement(p.ObjectPlacement)
        mn = up.get_local_placement(n.ObjectPlacement)
        if np.linalg.norm(mp[:3, 3] - mn[:3, 3]) > 0.5 or np.dot(mp[:3, 2], mn[:3, 2]) < 0.999:
            misplaced.append(mark)
    _check(rep, "Un IfcDistributionPort por boquilla", not missing,
           f"{len(nozzles)} boquillas, {len(port_by_name)} puertos; faltan: {', '.join(missing)}")
    _check(rep, "Puerto en la cara de brida", not misplaced, ", ".join(misplaced))

    # trazabilidad
    no_trace = []
    bad_json = []
    for e in parts + equipment:
        ps = ue.get_psets(e)
        tr = ps.get("GA2M_Traceability")
        if not tr:
            no_trace.append(e.Name)
            continue
        if "Fields" in tr:
            try:
                json.loads(tr["Fields"])
            except Exception:
                bad_json.append(e.Name)
    _check(rep, "Pset de trazabilidad en cada elemento", not no_trace, ", ".join(no_trace[:5]))
    _check(rep, "Trazas legibles (JSON)", not bad_json, ", ".join(bad_json[:5]))

    # geometría
    if geometry:
        try:
            mesh_list = meshes if meshes is not None else iter_meshes(ifc)
            with_rep = [e for e in ifc.by_type("IfcProduct") if e.Representation is not None
                        and not e.is_a("IfcPort")]
            got = {m.guid for m in mesh_list}
            failed = [e.Name for e in with_rep if e.GlobalId not in got]
            _check(rep, "Toda la geometría se tesela", not failed, ", ".join(failed[:5]))
            open_m = [m.name for m in mesh_list if not is_closed(m.mesh)]
            _check(rep, "Mallas cerradas (estancas)", not open_m, ", ".join(open_m[:5]), severity="warning")
            bounds = np.vstack([m.mesh.bounds for m in mesh_list]) if mesh_list else np.zeros((2, 3))
            rep.stats.update({"elements": len(mesh_list), "triangles": int(sum(len(m.mesh.faces) for m in mesh_list)),
                              "bbox_min_mm": bounds.min(axis=0).round(1).tolist(),
                              "bbox_max_mm": bounds.max(axis=0).round(1).tolist()})
            # el puerto debe ser el punto extremo de su boquilla
            mesh_by_guid = {m.guid: m.mesh for m in mesh_list}
            off = []
            for n in nozzles:
                mark = (n.Tag or "").split(":", 1)[-1]
                p = port_by_name.get(mark)
                if p is None or n.GlobalId not in mesh_by_guid:
                    continue
                mp = up.get_local_placement(p.ObjectPlacement)
                d = mp[:3, 2] / np.linalg.norm(mp[:3, 2])
                ext = float(np.max(mesh_by_guid[n.GlobalId].vertices @ d))
                if abs(ext - float(mp[:3, 3] @ d)) > 1.0:
                    off.append(f"{mark} ({ext - float(mp[:3, 3] @ d):+.1f} mm)")
            _check(rep, "Cara de brida = extremo de la boquilla", not off, ", ".join(off[:5]))
        except Exception as exc:  # pragma: no cover
            _check(rep, "Toda la geometría se tesela", False, repr(exc))
    rep.stats.update({"products": len(ifc.by_type("IfcProduct")), "nozzles": len(nozzles),
                      "ports": len(port_by_name), "psets": len(ifc.by_type("IfcPropertySet"))})

    if ids:
        rep.ids = run_ids(ifc, html_path=ids_html)
    return rep

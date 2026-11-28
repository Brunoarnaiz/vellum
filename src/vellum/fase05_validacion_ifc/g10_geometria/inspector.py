"""G10 · Inspector geométrico independiente de ida y vuelta (A09).

Reabre el fichero IFC generado, tesela la geometría materializada en coordenadas de mundo (mm) sin confiar en los
PropertySets escritos por el compilador y la compara contra las dimensiones y posiciones esperadas del
``EquipmentModel`` y de su ``Assembly``: posición, elevación, azimut y dirección de boquillas, bridas, virola, TL-TL,
fondos, faldón, anillo base, silletas, altura total y choques.

Alimenta la tabla ``ifc_inspections`` y genera ``Fault`` de tipo ``incorrecto`` ante cualquier discrepancia (p. ej.
radio vs. diámetro o unidades/colocación erróneas).

Viene de hack-tc03: ``ga2model/ifc/inspector.py``. El ``Assembly`` ya no se construye aquí (es de la fase 04): llega
como parámetro obligatorio.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import ifcopenshell
import ifcopenshell.util.unit as uu
import numpy as np
from pydantic import BaseModel, Field

from vellum.core.contrato.esquema import EquipmentModel, EquipmentType
from vellum.core.contrato.faults import Fault, FaultKind, FaultSeverity

from ..lectura import ElementMesh, iter_meshes, open_ifc, ports


class InspectionTolerances(BaseModel):
    unit_scale: float = 1e-9
    shell_od_mm: float = 2.0
    tl_tl_mm: float = 5.0
    overall_height_mm: float = 5.0
    head_depth_mm: float = 5.0
    skirt_height_mm: float = 5.0
    base_ring_od_mm: float = 5.0
    baseplate_mm: float = 5.0
    saddle_width_mm: float = 5.0
    nozzle_xyz_mm: float = 2.0
    nozzle_elev_mm: float = 2.0
    nozzle_azimuth_deg: float = 0.5
    nozzle_dir_deg: float = 0.5
    flange_od_mm: float = 3.0
    flange_clearance_mm: float = 2.0


class InspectionCheck(BaseModel):
    component_id: str
    check_code: str
    expected_value: float | None = None
    measured_value: float | None = None
    unit: str = "mm"
    error_abs: float | None = None
    tolerance: float
    result: str  # PASS | FAIL | UNKNOWN
    method: str = "trimesh_world_mm"
    detail: str = ""
    field_path: str | None = None


class InspectionReport(BaseModel):
    file: str | None = None
    tag: str
    checks: list[InspectionCheck] = Field(default_factory=list)
    faults: list[Fault] = Field(default_factory=list)

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(c.result == "PASS" for c in self.checks)

    def to_gold_rows(self, artifact_id: str, inspected_at: str | None = None) -> list[dict[str, Any]]:
        ts = inspected_at or _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()
        return [
            {
                "artifact_id": artifact_id,
                "component_id": c.component_id,
                "check_code": c.check_code,
                "expected_value": None if c.expected_value is None else round(float(c.expected_value), 6),
                "measured_value": None if c.measured_value is None else round(float(c.measured_value), 6),
                "unit": c.unit,
                "error_abs": None if c.error_abs is None else round(float(c.error_abs), 6),
                "tolerance": round(float(c.tolerance), 6),
                "result": c.result,
                "method": c.method,
                "inspected_at": ts,
            }
            for c in self.checks
        ]

    def to_markdown(self) -> str:
        lines = [
            f"### Inspección geométrica A09 — {self.tag} ({'PASS' if self.passed else 'FAIL'})",
            "",
            "| Componente | Check | Esperado | Medido | Error | Tol | Resultado |",
            "|---|---|---:|---:|---:|---:|---|",
        ]
        for c in self.checks:
            exp = "—" if c.expected_value is None else f"{c.expected_value:.3f}"
            meas = "—" if c.measured_value is None else f"{c.measured_value:.3f}"
            err = "—" if c.error_abs is None else f"{c.error_abs:.3f}"
            lines.append(
                f"| `{c.component_id}` | `{c.check_code}` | {exp} | {meas} | {err} | {c.tolerance:g} | {c.result} |"
            )
        return "\n".join(lines)


def _fault_id(*parts: Any) -> str:
    return hashlib.sha1(json.dumps(parts, default=str).encode()).hexdigest()[:12]


def _radial_od(verts: np.ndarray, axis_idx: int) -> float:
    perp = [i for i in range(3) if i != axis_idx]
    xy = verts[:, perp]
    center = 0.5 * (xy.min(axis=0) + xy.max(axis=0))
    return float(2.0 * np.max(np.linalg.norm(xy - center, axis=1)))


def _face_center_and_od(verts: np.ndarray, d: np.ndarray) -> tuple[np.ndarray, float]:
    nrm = float(np.linalg.norm(d))
    dn = d / nrm if nrm > 1e-9 else np.array([0.0, 0.0, 1.0])
    proj = verts @ dn
    pmax = float(np.max(proj))
    if not math.isfinite(pmax):
        pmax = 0.0
    face_verts = verts[proj >= pmax - 1.0]
    if len(face_verts) == 0:
        face_verts = verts[np.argsort(proj)[-8:]]
    center = 0.5 * (face_verts.min(axis=0) + face_verts.max(axis=0))
    rel = face_verts - center
    radial = rel - np.outer(rel @ dn, dn)
    od = float(2.0 * np.max(np.linalg.norm(radial, axis=1)))
    return center, od


def inspect_ifc(
    source: str | Path | ifcopenshell.file,
    expected: EquipmentModel,
    *,
    assembly: Any,
    tolerances: InspectionTolerances | None = None,
    meshes: list[ElementMesh] | None = None,
) -> InspectionReport:
    """Reabre el IFC, mide la geometría materializada y comprueba fidelidad frente a ``expected``.

    ``assembly`` es la geometría esperada que construyó la fase 04 (``geometria.build_assembly`` con el mismo origen y
    la misma plantilla que el IFC); se usa por sus atributos (``components``, ``component(key)``, y de cada componente
    ``key``, ``kind``, ``props``, ``port`` y ``mesh()``), sin importar la fase 04."""
    if assembly is None:
        raise ValueError("G10 necesita el Assembly esperado de la fase 04 (Compilacion.assembly)")
    tol = tolerances or InspectionTolerances()
    ifc = open_ifc(source)
    tag = expected.tag_value
    rep = InspectionReport(
        file=str(source) if not isinstance(source, ifcopenshell.file) else None,
        tag=tag,
    )
    asm = assembly
    mesh_list: list[ElementMesh] = meshes if meshes is not None else iter_meshes(ifc, include_ports=False, with_props=False)
    by_tag: dict[str, ElementMesh] = {m.tag: m for m in mesh_list if m.tag}
    ifc_ports = {p["name"]: p for p in ports(ifc) if p.get("name")}

    def add_check(
        component_id: str,
        check_code: str,
        exp_val: float | None,
        meas_val: float | None,
        unit: str,
        err: float | None,
        tolerance: float,
        result: str,
        method: str = "trimesh_world_mm",
        detail: str = "",
        field_path: str | None = None,
    ) -> None:
        chk = InspectionCheck(
            component_id=component_id,
            check_code=check_code,
            expected_value=exp_val,
            measured_value=meas_val,
            unit=unit,
            error_abs=err,
            tolerance=tolerance,
            result=result,
            method=method,
            detail=detail,
            field_path=field_path,
        )
        rep.checks.append(chk)
        if result != "PASS":
            rep.faults.append(
                Fault(
                    id=_fault_id("A09", tag, component_id, check_code, result),
                    kind=FaultKind.INCORRECT,
                    severity=FaultSeverity.BLOCKING,
                    field=field_path,
                    message=detail or f"Inspección IFC {component_id} {check_code}: {result} (error={err})",
                    rule="A09:IFC_INSPECTOR",
                    values={
                        "component_id": component_id,
                        "check_code": check_code,
                        "expected": exp_val,
                        "measured": meas_val,
                        "error_abs": err,
                        "tolerance": tolerance,
                        "unit": unit,
                    },
                )
            )

    # 1. Unidades (debe ser mm -> escala 0.001 m/unit)
    scale = float(uu.calculate_unit_scale(ifc))
    scale_err = abs(scale - 0.001)
    add_check(
        "ROOT",
        "UNIT_SCALE",
        0.001,
        scale,
        "m/unit",
        scale_err,
        tol.unit_scale,
        "PASS" if scale_err <= tol.unit_scale else "FAIL",
        method="ifc_unit_assignment",
        detail=f"Escala de longitud IFC={scale} (esperada 0.001 m = mm)",
    )

    ax_idx = 0 if expected.etype in (EquipmentType.HORIZONTAL_VESSEL, EquipmentType.HEAT_EXCHANGER) else 2
    perp_axes = [i for i in range(3) if i != ax_idx]
    shell_zones: list[tuple[float, float, float, np.ndarray]] = []

    # 1b. Altura / longitud total instalada (OVERALL_HEIGHT) sobre todas las mallas
    exp_all_verts = [c.mesh().vertices[:, ax_idx] for c in asm.components]
    meas_all_verts = [m.mesh.vertices[:, ax_idx] for m in mesh_list if len(m.mesh.vertices) > 0]
    if exp_all_verts and meas_all_verts:
        exp_oh = float(max(v.max() for v in exp_all_verts) - min(v.min() for v in exp_all_verts))
        meas_oh = float(max(v.max() for v in meas_all_verts) - min(v.min() for v in meas_all_verts))
        oh_err = abs(meas_oh - exp_oh)
        add_check(
            "ROOT",
            "OVERALL_HEIGHT",
            exp_oh,
            meas_oh,
            "mm",
            oh_err,
            tol.overall_height_mm,
            "PASS" if oh_err <= tol.overall_height_mm else "FAIL",
            detail=f"Extensión total medida {meas_oh:.2f} mm vs esperada {exp_oh:.2f} mm",
        )

    # 2. Envolvente / soporte (recipientes y tanques)
    if expected.etype not in (EquipmentType.PUMP, EquipmentType.COMPRESSOR) and asm.component("ENVELOPE") is None:
        shell_comps = [c for c in asm.components if c.kind == "shell"]
        for sc in shell_comps:
            em = by_tag.get(sc.key)
            exp_od = float(sc.props.get("OutsideDiameter_mm") or _radial_od(sc.mesh().vertices, ax_idx))
            if em is None or len(em.mesh.vertices) == 0:
                add_check(sc.key, "SHELL_OD", exp_od, None, "mm", None, tol.shell_od_mm, "UNKNOWN",
                          detail=f"No se encontró malla para {sc.key}", field_path="shell.outside_diameter")
                continue
            meas_od = _radial_od(em.mesh.vertices, ax_idx)
            s_min = float(em.mesh.vertices[:, ax_idx].min())
            s_max = float(em.mesh.vertices[:, ax_idx].max())
            perp_v = em.mesh.vertices[:, perp_axes]
            axis_perp = 0.5 * (perp_v.min(axis=0) + perp_v.max(axis=0))
            shell_zones.append((s_min, s_max, meas_od / 2.0, axis_perp))
            err = abs(meas_od - exp_od)
            add_check(
                sc.key,
                "SHELL_OD",
                exp_od,
                meas_od,
                "mm",
                err,
                tol.shell_od_mm,
                "PASS" if err <= tol.shell_od_mm else "FAIL",
                detail=f"OD medido {meas_od:.2f} mm vs esperado {exp_od:.2f} mm",
                field_path="shell.outside_diameter",
            )

        body_comps = [c for c in asm.components if c.kind in ("shell", "cone")]
        if body_comps:
            exp_verts = np.vstack([c.mesh().vertices for c in body_comps])
            exp_tl = float(exp_verts[:, ax_idx].max() - exp_verts[:, ax_idx].min())
            meas_parts = [by_tag[c.key].mesh.vertices for c in body_comps if c.key in by_tag]
            if len(meas_parts) == len(body_comps):
                mv = np.vstack(meas_parts)
                meas_tl = float(mv[:, ax_idx].max() - mv[:, ax_idx].min())
                err = abs(meas_tl - exp_tl)
                add_check(
                    "SHELL",
                    "TL_TL",
                    exp_tl,
                    meas_tl,
                    "mm",
                    err,
                    tol.tl_tl_mm,
                    "PASS" if err <= tol.tl_tl_mm else "FAIL",
                    detail=f"TL-TL medida {meas_tl:.2f} mm vs esperada {exp_tl:.2f} mm",
                    field_path="shell.tangent_length",
                )
            else:
                add_check("SHELL", "TL_TL", exp_tl, None, "mm", None, tol.tl_tl_mm, "UNKNOWN",
                          detail="Faltan tramos de envolvente en el IFC", field_path="shell.tangent_length")

        # Fondos (HEAD_DEPTH)
        for head_c in (c for c in asm.components if c.kind == "head"):
            hm = by_tag.get(head_c.key)
            exp_hd = float(head_c.mesh().vertices[:, ax_idx].max() - head_c.mesh().vertices[:, ax_idx].min())
            hfpath = "top_head.type" if head_c.key.endswith("TOP") else "bottom_head.type"
            if hm is None or len(hm.mesh.vertices) == 0:
                add_check(head_c.key, "HEAD_DEPTH", exp_hd, None, "mm", None, tol.head_depth_mm, "UNKNOWN",
                          field_path=hfpath)
            else:
                meas_hd = float(hm.mesh.vertices[:, ax_idx].max() - hm.mesh.vertices[:, ax_idx].min())
                err_hd = abs(meas_hd - exp_hd)
                add_check(
                    head_c.key, "HEAD_DEPTH", exp_hd, meas_hd, "mm", err_hd, tol.head_depth_mm,
                    "PASS" if err_hd <= tol.head_depth_mm else "FAIL",
                    detail=f"Profundidad {head_c.key} medida {meas_hd:.2f} mm vs {exp_hd:.2f} mm",
                    field_path=hfpath,
                )

        skirt_c = asm.component("SKIRT")
        base_c = asm.component("BASE_RING")
        if skirt_c is not None:
            exp_parts = [skirt_c.mesh().vertices] + ([base_c.mesh().vertices] if base_c is not None else [])
            exp_sk_v = np.vstack(exp_parts)
            exp_h = float(exp_sk_v[:, 2].max() - exp_sk_v[:, 2].min())
            if "SKIRT" in by_tag and (base_c is None or "BASE_RING" in by_tag):
                meas_parts = [by_tag["SKIRT"].mesh.vertices] + (
                    [by_tag["BASE_RING"].mesh.vertices] if base_c is not None else []
                )
                mv = np.vstack(meas_parts)
                meas_h = float(mv[:, 2].max() - mv[:, 2].min())
                err = abs(meas_h - exp_h)
                add_check(
                    "SKIRT",
                    "SKIRT_HEIGHT",
                    exp_h,
                    meas_h,
                    "mm",
                    err,
                    tol.skirt_height_mm,
                    "PASS" if err <= tol.skirt_height_mm else "FAIL",
                    detail=f"Altura soporte medida {meas_h:.2f} mm vs esperada {exp_h:.2f} mm",
                    field_path="support.skirt.height",
                )
            else:
                add_check("SKIRT", "SKIRT_HEIGHT", exp_h, None, "mm", None, tol.skirt_height_mm, "UNKNOWN",
                          detail="Falta malla de faldón o anillo base", field_path="support.skirt.height")

        if base_c is not None:
            exp_bod = float(base_c.props.get("OutsideDiameter_mm") or _radial_od(base_c.mesh().vertices, 2))
            bm = by_tag.get("BASE_RING")
            if bm is None or len(bm.mesh.vertices) == 0:
                add_check("BASE_RING", "BASE_RING_OD", exp_bod, None, "mm", None, tol.base_ring_od_mm, "UNKNOWN",
                          field_path="support.skirt.base_ring_od")
            else:
                meas_bod = _radial_od(bm.mesh.vertices, 2)
                err = abs(meas_bod - exp_bod)
                add_check(
                    "BASE_RING",
                    "BASE_RING_OD",
                    exp_bod,
                    meas_bod,
                    "mm",
                    err,
                    tol.base_ring_od_mm,
                    "PASS" if err <= tol.base_ring_od_mm else "FAIL",
                    detail=f"OD anillo base medido {meas_bod:.2f} mm vs esperado {exp_bod:.2f} mm",
                    field_path="support.skirt.base_ring_od",
                )

        # Patas y silletas
        for leg_c in (c for c in asm.components if c.kind == "leg"):
            lm = by_tag.get(leg_c.key)
            exp_lh = float(leg_c.mesh().bounds[1][2] - leg_c.mesh().bounds[0][2])
            if lm is None or len(lm.mesh.vertices) == 0:
                add_check(leg_c.key, "LEG_HEIGHT", exp_lh, None, "mm", None, tol.skirt_height_mm, "UNKNOWN",
                          field_path="support.legs.height")
            else:
                meas_lh = float(lm.mesh.bounds[1][2] - lm.mesh.bounds[0][2])
                err = abs(meas_lh - exp_lh)
                add_check(
                    leg_c.key, "LEG_HEIGHT", exp_lh, meas_lh, "mm", err, tol.skirt_height_mm,
                    "PASS" if err <= tol.skirt_height_mm else "FAIL",
                    detail=f"Altura {leg_c.key} medida {meas_lh:.2f} mm vs {exp_lh:.2f} mm",
                    field_path="support.legs.height",
                )

        for sad_c in (c for c in asm.components if c.kind == "saddle"):
            sm = by_tag.get(sad_c.key)
            exp_sw = float(sad_c.props.get("Width_mm") or (sad_c.mesh().bounds[1][0] - sad_c.mesh().bounds[0][0]))
            if sm is None or len(sm.mesh.vertices) == 0:
                add_check(sad_c.key, "SADDLE_WIDTH", exp_sw, None, "mm", None, tol.saddle_width_mm, "UNKNOWN",
                          field_path="support.saddles.width")
            else:
                meas_sw = float(sm.mesh.bounds[1][0] - sm.mesh.bounds[0][0])
                err = abs(meas_sw - exp_sw)
                add_check(
                    sad_c.key, "SADDLE_WIDTH", exp_sw, meas_sw, "mm", err, tol.saddle_width_mm,
                    "PASS" if err <= tol.saddle_width_mm else "FAIL",
                    detail=f"Ancho {sad_c.key} medido {meas_sw:.2f} mm vs {exp_sw:.2f} mm",
                    field_path="support.saddles.width",
                )

    # 2b. Máquinas / paquetes / generic_box
    env_c = asm.component("ENVELOPE")
    if env_c is not None:
        eb = env_c.mesh().bounds
        em_env = by_tag.get("ENVELOPE")
        for dim_idx, code, label, fpath in (
            (0, "ENVELOPE_LENGTH", "Longitud", "package.baseplate_length"),
            (1, "ENVELOPE_WIDTH", "Ancho", "package.baseplate_width"),
            (2, "ENVELOPE_HEIGHT", "Altura", "package.baseplate_height"),
        ):
            exp_d = float(eb[1][dim_idx] - eb[0][dim_idx])
            if em_env is None or len(em_env.mesh.vertices) == 0:
                add_check("ENVELOPE", code, exp_d, None, "mm", None, tol.baseplate_mm, "UNKNOWN", field_path=fpath)
            else:
                meas_d = float(em_env.mesh.bounds[1][dim_idx] - em_env.mesh.bounds[0][dim_idx])
                err_d = abs(meas_d - exp_d)
                add_check(
                    "ENVELOPE", code, exp_d, meas_d, "mm", err_d, tol.baseplate_mm,
                    "PASS" if err_d <= tol.baseplate_mm else "FAIL",
                    detail=f"{label} envolvente genérica {meas_d:.2f} mm vs {exp_d:.2f} mm",
                    field_path=fpath,
                )

    if expected.etype in (EquipmentType.PUMP, EquipmentType.COMPRESSOR) or asm.component("BASEPLATE") is not None:
        bp = asm.component("BASEPLATE")
        if bp is not None:
            exp_b = bp.mesh().bounds
            exp_lx = float(exp_b[1][0] - exp_b[0][0])
            exp_ly = float(exp_b[1][1] - exp_b[0][1])
            bm = by_tag.get("BASEPLATE")
            if bm is None or len(bm.mesh.vertices) == 0:
                add_check("BASEPLATE", "BASEPLATE_LENGTH", exp_lx, None, "mm", None, tol.baseplate_mm, "UNKNOWN",
                          field_path="package.baseplate_length")
                add_check("BASEPLATE", "BASEPLATE_WIDTH", exp_ly, None, "mm", None, tol.baseplate_mm, "UNKNOWN",
                          field_path="package.baseplate_width")
            else:
                mb = bm.mesh.bounds
                meas_lx = float(mb[1][0] - mb[0][0])
                meas_ly = float(mb[1][1] - mb[0][1])
                err_x = abs(meas_lx - exp_lx)
                err_y = abs(meas_ly - exp_ly)
                add_check(
                    "BASEPLATE", "BASEPLATE_LENGTH", exp_lx, meas_lx, "mm", err_x, tol.baseplate_mm,
                    "PASS" if err_x <= tol.baseplate_mm else "FAIL",
                    detail=f"Longitud bancada medida {meas_lx:.2f} mm vs {exp_lx:.2f} mm",
                    field_path="package.baseplate_length",
                )
                add_check(
                    "BASEPLATE", "BASEPLATE_WIDTH", exp_ly, meas_ly, "mm", err_y, tol.baseplate_mm,
                    "PASS" if err_y <= tol.baseplate_mm else "FAIL",
                    detail=f"Ancho bancada medido {meas_ly:.2f} mm vs {exp_ly:.2f} mm",
                    field_path="package.baseplate_width",
                )
        cas = asm.component("CASING")
        if cas is not None:
            exp_cod = float(cas.props.get("Diameter_mm") or _radial_od(cas.mesh().vertices, 0))
            cm = by_tag.get("CASING")
            if cm is None or len(cm.mesh.vertices) == 0:
                add_check("CASING", "CASING_OD", exp_cod, None, "mm", None, tol.shell_od_mm, "UNKNOWN",
                          field_path="package.casing_diameter")
            else:
                meas_cod = _radial_od(cm.mesh.vertices, 0)
                err_c = abs(meas_cod - exp_cod)
                add_check(
                    "CASING", "CASING_OD", exp_cod, meas_cod, "mm", err_c, tol.shell_od_mm,
                    "PASS" if err_c <= tol.shell_od_mm else "FAIL",
                    detail=f"OD carcasa medido {meas_cod:.2f} mm vs {exp_cod:.2f} mm",
                    field_path="package.casing_diameter",
                )

    # 3. Boquillas: posición XYZ, elevación, acimut, dirección, OD de brida, holgura y colisiones
    measured_nozzles: list[tuple[str, np.ndarray, float, np.ndarray]] = []
    for nc in (c for c in asm.components if c.kind == "nozzle" and c.port is not None):
        assert nc.port is not None
        mark = nc.port.mark
        fpath = f"nozzles[{mark}]"
        em = by_tag.get(nc.key)
        ip = ifc_ports.get(mark)
        if em is None or len(em.mesh.vertices) == 0:
            add_check(nc.key, "NOZZLE_XYZ_ERR", 0.0, None, "mm", None, tol.nozzle_xyz_mm, "UNKNOWN",
                      detail=f"Boquilla {mark} sin malla en el IFC", field_path=f"{fpath}.projection")
            continue
        exp_dir = nc.port.direction / np.linalg.norm(nc.port.direction)
        meas_dir = ip["direction"] if ip is not None else exp_dir
        meas_dir = meas_dir / np.linalg.norm(meas_dir)
        ang_err = float(math.degrees(math.acos(float(np.clip(np.dot(exp_dir, meas_dir), -1.0, 1.0)))))
        if ip is None:
            add_check(nc.key, "NOZZLE_DIR_ERR", 0.0, None, "deg", None, tol.nozzle_dir_deg, "UNKNOWN",
                      detail=f"Puerto {mark} ausente en el IFC", field_path=f"{fpath}.orientation")
        else:
            add_check(
                nc.key,
                "NOZZLE_DIR_ERR",
                0.0,
                ang_err,
                "deg",
                ang_err,
                tol.nozzle_dir_deg,
                "PASS" if ang_err <= tol.nozzle_dir_deg else "FAIL",
                method="ifc_port_placement",
                detail=f"Error angular de puerto {mark}: {ang_err:.3f}°",
                field_path=f"{fpath}.orientation",
            )

        face_center, meas_fod = _face_center_and_od(em.mesh.vertices, meas_dir)
        measured_nozzles.append((mark, face_center, meas_fod / 2.0, em.mesh.bounds))
        xyz_err = float(np.linalg.norm(face_center - nc.port.position))
        if ip is not None:
            port_vs_mesh = float(np.linalg.norm(ip["position"] - face_center))
            xyz_err = max(xyz_err, port_vs_mesh)
        add_check(
            nc.key,
            "NOZZLE_XYZ_ERR",
            0.0,
            xyz_err,
            "mm",
            xyz_err,
            tol.nozzle_xyz_mm,
            "PASS" if xyz_err <= tol.nozzle_xyz_mm else "FAIL",
            detail=f"Cara de brida {mark} medida en {np.round(face_center, 1).tolist()} vs {np.round(nc.port.position, 1).tolist()}",
            field_path=f"{fpath}.projection",
        )

        # Desglose: error de elevación (eje principal) y error de acimut (solo si r > 50 mm)
        elev_err = abs(float(face_center[ax_idx] - nc.port.position[ax_idx]))
        add_check(
            nc.key,
            "NOZZLE_ELEV_ERR",
            float(nc.port.position[ax_idx]),
            float(face_center[ax_idx]),
            "mm",
            elev_err,
            tol.nozzle_elev_mm,
            "PASS" if elev_err <= tol.nozzle_elev_mm else "FAIL",
            detail=f"Elevación/cota {mark} medida {face_center[ax_idx]:.2f} mm vs {nc.port.position[ax_idx]:.2f} mm",
            field_path=f"{fpath}.elevation",
        )
        coord_ax = float(face_center[ax_idx])
        matching_zones = [(r, ctr) for s0, s1, r, ctr in shell_zones if s0 - 1.0 <= coord_ax <= s1 + 1.0]
        axis_perp = matching_zones[0][1] if matching_zones else (shell_zones[0][3] if shell_zones else np.zeros(2))
        exp_p = nc.port.position[perp_axes] - axis_perp
        meas_p = face_center[perp_axes] - axis_perp
        if math.hypot(float(exp_p[0]), float(exp_p[1])) > 50.0:
            if math.hypot(float(meas_p[0]), float(meas_p[1])) < 1e-6:
                az_err = 180.0
            else:
                deg_a = math.degrees(math.atan2(float(exp_p[0]), float(exp_p[1])))
                deg_b = math.degrees(math.atan2(float(meas_p[0]), float(meas_p[1])))
                az_err = abs((deg_b - deg_a + 180.0) % 360.0 - 180.0)
            add_check(
                nc.key,
                "NOZZLE_AZIMUTH_ERR",
                0.0,
                az_err,
                "deg",
                az_err,
                tol.nozzle_azimuth_deg,
                "PASS" if az_err <= tol.nozzle_azimuth_deg else "FAIL",
                detail=f"Error de acimut {mark}: {az_err:.3f}°",
                field_path=f"{fpath}.orientation",
            )

        # Comprobar que la brida radial queda fuera de la envolvente medida
        if matching_zones and abs(float(exp_dir[ax_idx])) < 0.25:
            req_r = max(r for r, _ in matching_zones)
            face_r = math.hypot(float(meas_p[0]), float(meas_p[1]))
            err_out = max(0.0, req_r - face_r)
            ok_out = face_r >= req_r - tol.flange_clearance_mm
            add_check(
                nc.key,
                "FLANGE_OUTSIDE_SHELL",
                req_r,
                face_r,
                "mm",
                err_out,
                tol.flange_clearance_mm,
                "PASS" if ok_out else "FAIL",
                detail=f"Radio brida {mark} = {face_r:.1f} mm (envolvente {req_r:.1f} mm)",
                field_path=f"{fpath}.projection",
            )

        exp_fod = nc.props.get("FlangeOD_mm")
        if exp_fod is not None:
            fod_err = abs(meas_fod - float(exp_fod))
            add_check(
                nc.key,
                "FLANGE_OD",
                float(exp_fod),
                meas_fod,
                "mm",
                fod_err,
                tol.flange_od_mm,
                "PASS" if fod_err <= tol.flange_od_mm else "FAIL",
                detail=f"OD brida {mark} medido {meas_fod:.2f} mm vs esperado {float(exp_fod):.2f} mm",
                field_path=f"{fpath}.size",
            )

    # 4. Colisión 3D entre boquillas/bridas materializadas en el IFC
    if len(measured_nozzles) >= 2:
        clashes: list[str] = []
        for i in range(len(measured_nozzles)):
            m_i, c_i, r_i, b_i = measured_nozzles[i]
            for j in range(i + 1, len(measured_nozzles)):
                m_j, c_j, r_j, b_j = measured_nozzles[j]
                aabb_hit = all(b_i[1][k] > b_j[0][k] + 2.0 and b_j[1][k] > b_i[0][k] + 2.0 for k in range(3))
                if aabb_hit and float(np.linalg.norm(c_i - c_j)) < (r_i + r_j - 2.0):
                    clashes.append(f"{m_i}<->{m_j}")
        add_check(
            "NOZZLES",
            "NOZZLE_COLLISION",
            0.0,
            float(len(clashes)),
            "count",
            float(len(clashes)),
            0.0,
            "PASS" if not clashes else "FAIL",
            detail=("Sin colisiones entre boquillas" if not clashes else f"Colisión detectada: {', '.join(clashes)}"),
            field_path="nozzles",
        )

    return rep

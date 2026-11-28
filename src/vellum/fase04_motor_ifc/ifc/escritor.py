"""Escritor IFC4 (conmutador IFC4X3) para equipos de proceso.

Estructura::

    IfcProject
      └─ IfcSite
           └─ IfcTank | IfcPump | IfcCompressor | IfcHeatExchanger   (TAG)
                ├─ IfcBuildingElementPart   envolvente, conos, fondos, carcasa...
                ├─ IfcDiscreteAccessory     faldón, anillo base, silletas, patas, bancada
                ├─ IfcPipeFitting           boquillas (cuello + cubo + brida)
                ├─ IfcElectricMotor         accionamiento de máquinas
                └─ IfcDistributionPort      uno por boquilla, en la cara de brida (IfcRelNests)

* Unidades: mm, m², m³, rad, kg, Pa, °C.
* Geometría paramétrica (IfcExtrudedAreaSolid / IfcRevolvedAreaSolid) o teselada (IfcTriangulatedFaceSet) con
  ``geometry="tessellated"``.
* Psets: ``Pset_TankTypeCommon`` (estándar), ``GA2M_Equipment``, ``GA2M_DesignData``, ``GA2M_Geometry``,
  ``GA2M_Nozzle`` y ``GA2M_Traceability`` en cada elemento. Los nombres ``GA2M_*`` se mantienen: los exige el IDS
  de G09 y los lee el visor.
* GlobalId deterministas por TAG + componente (``vellum.core.contrato.guids``).
* ``revision_delta`` (opcional) es el delta semántico de la fase 06 (``RevisionDelta``): se usa por sus atributos
  (``all_changes``, ``changes``, ``rev_a``, ``rev_b``, ``n_root_causes``, ``pending``, ``administrative``), sin
  importarlo, y con ``highlight_diff`` colorea el IFC de diferencias.

Viene de hack-tc03: ``ga2model/ifc/writer.py``.
"""
from __future__ import annotations

import datetime as _dt
from collections import defaultdict
from pathlib import Path
from typing import Any

import ifcopenshell
import ifcopenshell.api.aggregate
import ifcopenshell.api.context
import ifcopenshell.api.material
import ifcopenshell.api.project
import ifcopenshell.api.root
import ifcopenshell.api.spatial
import ifcopenshell.api.unit
import numpy as np

from vellum import __version__
from vellum.core.contrato import esquema as S
from vellum.core.contrato.esquema import EquipmentModel, EquipmentType, Status
from vellum.core.contrato.faults import FaultReport
from vellum.core.normas.bridas import detect_flange_series
from vellum.core.normas.tuberia import nps_to_dn

from ..geometria import Assembly, build_assembly, frame
from .correspondencias import (DIFF_COLORS, EQUIPMENT_CLASS, PART_CLASS, _diff_index, _faults_for, _fields_for,
                               _material_name)
from vellum.core.contrato.guids import element_guid, stabilize, stable_guid
from .propiedades import _Propiedades
from .representacion import _Representacion

GENERATOR = f"Vellum {__version__}"


class IfcWriter(_Representacion, _Propiedades):
    def __init__(self, schema: str = "IFC4", geometry: str = "parametric", origin: str = "datum",
                 timestamp: str | None = None, project_name: str = "Vellum"):
        if schema not in ("IFC4", "IFC4X3"):
            raise ValueError("schema debe ser IFC4 o IFC4X3")
        self.schema = schema
        self.geometry = geometry
        self.origin = origin
        self.timestamp = timestamp
        self.project_name = project_name

    # ------------------------------------------------------------- escritura
    def build(self, model: EquipmentModel, assembly: Assembly | None = None,
              fault_report: FaultReport | None = None,
              revision_delta: Any = None,
              *,
              highlight_diff: bool = False,
              previous_assembly: Assembly | None = None) -> ifcopenshell.file:
        asm = assembly or build_assembly(model, origin=self.origin)
        tag = model.tag_value
        f = self.f = ifcopenshell.api.project.create_file(version=self.schema)
        self._styles: dict[tuple[str, float], Any] = {}
        self._ports = []
        diff_idx = _diff_index(revision_delta) if revision_delta is not None else None
        stamp = self.timestamp or _dt.datetime.now().replace(microsecond=0).isoformat()
        f.header.file_name.name = f"{tag}_rev{model.rev}.ifc"
        f.header.file_name.time_stamp = stamp
        f.header.file_name.author = ("Vellum",)
        f.header.file_name.organization = ("Vellum",)
        f.header.file_name.preprocessor_version = GENERATOR
        f.header.file_name.originating_system = GENERATOR
        f.header.file_description.description = ("ViewDefinition [DesignTransferView]",)

        project = ifcopenshell.api.root.create_entity(f, "IfcProject", name=self.project_name)
        project.GlobalId = element_guid(tag, "PROJECT")
        project.Description = str(model.project.value or "")
        units = [
            ifcopenshell.api.unit.add_si_unit(f, "LENGTHUNIT", "MILLI"),
            ifcopenshell.api.unit.add_si_unit(f, "AREAUNIT"),
            ifcopenshell.api.unit.add_si_unit(f, "VOLUMEUNIT"),
            ifcopenshell.api.unit.add_si_unit(f, "PLANEANGLEUNIT"),
            ifcopenshell.api.unit.add_si_unit(f, "MASSUNIT", "KILO"),
            ifcopenshell.api.unit.add_si_unit(f, "PRESSUREUNIT"),
            ifcopenshell.api.unit.add_si_unit(f, "THERMODYNAMICTEMPERATUREUNIT"),
        ]
        units[-1].Name = "DEGREE_CELSIUS"
        project.UnitsInContext = f.createIfcUnitAssignment(units)  # orden fijo (determinista)
        model_ctx = ifcopenshell.api.context.add_context(f, context_type="Model")
        self.body = ifcopenshell.api.context.add_context(f, context_type="Model", context_identifier="Body",
                                                         target_view="MODEL_VIEW", parent=model_ctx)
        self.axis = ifcopenshell.api.context.add_context(f, context_type="Model", context_identifier="Axis",
                                                         target_view="GRAPH_VIEW", parent=model_ctx)
        site = ifcopenshell.api.root.create_entity(f, "IfcSite", name="Sitio")
        site.GlobalId = element_guid(tag, "SITE")
        f.createIfcRelAggregates(stable_guid("tmp-agg", tag, "site"), None, None, None, project, [site])
        site.ObjectPlacement = self._local_placement(np.eye(4))

        cls, pdt, otype = EQUIPMENT_CLASS.get(model.etype, EQUIPMENT_CLASS[EquipmentType.OTHER])
        equip = ifcopenshell.api.root.create_entity(f, cls, name=tag, predefined_type=pdt)
        equip.GlobalId = element_guid(tag, "EQUIPMENT")
        if otype:
            equip.ObjectType = otype
        equip.Description = str(model.title.value or "")
        equip.Tag = tag
        equip.ObjectPlacement = self._local_placement(np.eye(4), site.ObjectPlacement)
        f.createIfcRelContainedInSpatialStructure(stable_guid("tmp-cont", tag), None, None, None, [equip], site)

        all_fields = S.flatten(model)
        # materiales por tipo de componente
        d = model.design
        mat_groups: dict[str, list[Any]] = defaultdict(list)
        shell_mat_name = _material_name("shell", d)
        mat_groups[shell_mat_name].append(equip)

        parts = []
        for comp in asm.components:
            pcls, ppdt, potype = PART_CLASS.get(comp.kind, ("IfcBuildingElementProxy", "USERDEFINED", comp.kind))
            el = ifcopenshell.api.root.create_entity(f, pcls, name=f"{tag} {comp.name}", predefined_type=ppdt)
            if potype:
                el.ObjectType = potype
            el.GlobalId = element_guid(tag, comp.key)
            el.Tag = comp.key
            if comp.port is not None:
                pm = frame(comp.port.position, comp.port.direction)
            else:
                pm = np.eye(4)
            el.ObjectPlacement = self._local_placement(pm, equip.ObjectPlacement)
            dinfo = diff_idx.get(comp.key) if diff_idx is not None else None
            dstatus = dinfo["status"] if dinfo is not None else "UNCHANGED"
            if highlight_diff and diff_idx is not None:
                dcolor = DIFF_COLORS.get(dstatus, comp.color)
                dtrans = 0.35 if dstatus == "UNCHANGED" else 0.0
                el.Representation = self._representation(
                    comp, np.linalg.inv(pm), style_key=f"DIFF_{dstatus}", color=dcolor, transparency=dtrans
                )
            else:
                el.Representation = self._representation(comp, np.linalg.inv(pm))
            parts.append(el)
            mat_groups[_material_name(comp.kind, d)].append(el)
            geo_props = {k: v for k, v in comp.props.items()}
            if comp.kind == "nozzle":
                self._pset(el, "GA2M_Nozzle", geo_props)
            elif geo_props:
                self._pset(el, "GA2M_Geometry", geo_props)
            comp_faults = _faults_for(fault_report, comp)
            trace_props = self._trace_props(
                _fields_for(all_fields, comp), comp.assumptions, comp_faults, include_faults=fault_report is not None
            ) or {"ValidationStatus": Status.DRAFT.value, "FieldCount": 0, "SchemaVersion": S.SCHEMA_VERSION}
            self._pset(el, "GA2M_Traceability", trace_props)
            if revision_delta is not None:
                msgs = dinfo["messages"] if dinfo is not None else []
                discs = dinfo["disciplines"] if dinfo is not None else []
                self._pset(el, "GA2M_RevisionDiff", {
                    "ChangeStatus": dstatus,
                    "PreviousRevision": revision_delta.rev_a,
                    "ChangeCount": len(msgs),
                    "ChangeSummary": "; ".join(msgs)[:2000] if msgs else None,
                    "Disciplines": "; ".join(discs) if discs else None,
                })
            comp_guid = el.GlobalId
            # puerto en la cara de brida, anidado en el equipo (con línea eje piping 3D)
            if comp.port is not None:
                nps_val = float(comp.port.nps or 2.0)
                neck_od = float(comp.props.get("NeckOD_mm") or max(nps_val * 25.4, 21.3))
                neck_wt = float(comp.props.get("NeckWall_mm") or 6.0)
                inner_d = max(neck_od - 2.0 * neck_wt, neck_od * 0.6)
                try:
                    dn_val = nps_to_dn(nps_val)
                except KeyError:
                    dn_val = int(round(nps_val * 25.4))
                stub_mm = round(min(max(neck_od, 150.0), 400.0), 1)
                fseries = detect_flange_series(comp.port.flange_type)
                flange_std = f"ASME B16.47 Serie {fseries}" if (nps_val > 24 and fseries) else "ASME B16.5"
                port = f.createIfcDistributionPort(element_guid(tag, f"PORT:{comp.port.mark}"), None,
                                                   comp.port.mark, f"Cara de brida {comp.port.mark}", "PROCESS",
                                                   self._local_placement(frame(comp.port.position,
                                                                               comp.port.direction),
                                                                         equip.ObjectPlacement),
                                                   self._port_axis_representation(stub_mm),
                                                   comp.port.flow, "PIPE", "USERDEFINED")
                u = _unit_vec(comp.port.direction)
                port_props: dict[str, Any] = {
                    "ConnectionKey": f"{tag}:{comp.port.mark}:PORT",
                    "Mark": comp.port.mark, "NPS": comp.port.nps, "DN": dn_val, "Rating": comp.port.rating,
                    "ConnectionType": "FLANGED",
                    "FlangeStandard": flange_std,
                    "BoltHolesStraddleCenterline": True,
                    "PipingAxisLength_mm": stub_mm,
                    "FaceX_mm": float(round(comp.port.position[0], 2)),
                    "FaceY_mm": float(round(comp.port.position[1], 2)),
                    "FaceZ_mm": float(round(comp.port.position[2], 2)),
                    "DirX": float(round(u[0], 6)),
                    "DirY": float(round(u[1], 6)),
                    "DirZ": float(round(u[2], 6)),
                    "Facing": comp.port.facing,
                    "Schedule": comp.port.schedule,
                    "Service": comp.port.service,
                    "FlangeType": comp.port.flange_type,
                    "ConnectedEquipmentTag": comp.port.connected_tag,
                    "NozzleGlobalId": comp_guid,
                }
                self._pset(port, "Pset_DistributionPortTypePipe", {
                    "NominalDiameter": ("IfcPositiveLengthMeasure", float(dn_val)),
                    "InnerDiameter": ("IfcPositiveLengthMeasure", round(inner_d, 2)),
                    "OuterDiameter": ("IfcPositiveLengthMeasure", round(neck_od, 2)),
                    "WallThickness": ("IfcPositiveLengthMeasure", round(neck_wt, 2)),
                })
                self._pset(port, "GA2M_Port", port_props)
                self._ports.append(port)

        if highlight_diff and revision_delta is not None and previous_assembly is not None:
            curr_keys = {c.key for c in asm.components}
            removed_set = set((diff_idx or {}).get("__removed__", {}).get("keys", []))
            for pcomp in previous_assembly.components:
                is_removed = (pcomp.key not in curr_keys) or (pcomp.key in removed_set)
                is_modified = (diff_idx or {}).get(pcomp.key, {}).get("status") == "MODIFIED"
                if not (is_removed or is_modified):
                    continue
                gstatus = "REMOVED" if is_removed else "PREVIOUS_POSITION"
                ghost = ifcopenshell.api.root.create_entity(
                    f, "IfcBuildingElementProxy", name=f"{tag} PREV {pcomp.name}", predefined_type="USERDEFINED"
                )
                ghost.ObjectType = "DIFF_GHOST"
                ghost.GlobalId = element_guid(tag, f"PREV:{pcomp.key}")
                ghost.Tag = f"PREV:{pcomp.key}"
                ghost.ObjectPlacement = self._local_placement(np.eye(4), equip.ObjectPlacement)
                ghost.Representation = self._representation(
                    pcomp, np.eye(4), style_key=f"DIFF_{gstatus}", color=DIFF_COLORS[gstatus], transparency=0.55
                )
                self._pset(ghost, "GA2M_Traceability", {"ValidationStatus": Status.DRAFT.value, "FieldCount": 0})
                self._pset(ghost, "GA2M_RevisionDiff", {
                    "ChangeStatus": gstatus,
                    "PreviousRevision": revision_delta.rev_a,
                    "ChangeSummary": f"Posición/estado previo en rev {revision_delta.rev_a} ({pcomp.key})",
                })
                parts.append(ghost)
                mat_groups[_material_name(pcomp.kind, d)].append(ghost)
        if parts:
            f.createIfcRelAggregates(stable_guid("tmp-agg", tag, "parts"), None, None, None, equip, parts)
            for idx, (mname, elems) in enumerate(mat_groups.items()):
                mat = f.createIfcMaterial(mname, None, "steel")
                f.createIfcRelAssociatesMaterial(stable_guid("tmp-mat", tag, str(idx)), None, None, None, elems, mat)
        if self._ports:
            f.createIfcRelNests(stable_guid("tmp-nest", tag), None, "Puertos", None, equip, self._ports)

        # psets del equipo
        w = model.weights
        q = self._quantity
        od = S.mm(model.shell.outside_diameter) or (
            (S.mm(model.shell.inside_diameter) or 0) + 2 * (S.mm(model.shell.thickness) or 0)) or None
        if cls == "IfcTank":
            self._pset(equip, "Pset_TankTypeCommon", {
                "Reference": tag,
                "NominalLengthOrDiameter": ("IfcPositiveLengthMeasure", float(od)) if od else None,
                "NominalDepth": q(model.shell.tangent_length),
                "NominalCapacity": q(d.capacity),
                "OperatingWeight": q(w.operating),
                "NumberOfSections": len(model.shell.sections) or 1,
            })
        equip_props: dict[str, Any] = {
            "Tag": tag, "Revision": model.rev, "EquipmentType": model.etype.value,
            "Title": model.title.value, "SchemaVersion": S.SCHEMA_VERSION, "Generator": GENERATOR,
            "ContentHash": S.content_hash(model), "ElevationDatum": (model.conventions.elevation_datum.value.value
                                                                     if model.conventions.elevation_datum.value
                                                                     else None),
            "Origin": asm.origin, "DatumOffset_mm": float(round(asm.datum_offset, 3)),
            "AssumptionCount": len(asm.assumptions), "Warnings": "; ".join(asm.warnings),
            "NozzleCount": len(model.nozzles),
        }
        if fault_report is not None:
            equip_props["OpenFaultCount"] = sum(
                1 for flt in fault_report.faults if flt.status.value == "abierto"
            )
            equip_props["BlockingFaultCount"] = len(fault_report.blocking)
        self._pset(equip, "GA2M_Equipment", equip_props)
        self._pset(equip, "GA2M_DesignData", {
            "DesignCode": d.code.value, "DesignPressure": q(d.design_pressure),
            "DesignPressureText": _txt(d.design_pressure), "ExternalPressure": q(d.external_pressure),
            "DesignTemperature": q(d.design_temperature), "MinDesignTemperature": q(d.min_design_temperature),
            "OperatingPressure": q(d.operating_pressure), "OperatingTemperature": q(d.operating_temperature),
            "TestPressure": q(d.test_pressure), "CorrosionAllowance": q(d.corrosion_allowance),
            "JointEfficiency": d.joint_efficiency.value, "MaterialShell": d.material_shell.value,
            "MaterialHeads": d.material_heads.value, "MaterialNozzles": d.material_nozzles.value,
            "Fluid": d.fluid.value, "Capacity": q(d.capacity), "EmptyWeight": q(w.empty),
            "OperatingWeight": q(w.operating), "TestWeight": q(w.test),
            "CoGElevation": q(model.cog.elevation),
        })
        eq_faults = _faults_for(fault_report, None)
        eq_trace = self._trace_props(
            _fields_for(all_fields, None),
            [a for a in asm.assumptions if not a.path.startswith("nozzles[")],
            eq_faults,
            include_faults=fault_report is not None,
        ) or {"ValidationStatus": Status.DRAFT.value, "FieldCount": 0, "SchemaVersion": S.SCHEMA_VERSION}
        if not eq_trace.get("SourceDocuments"):
            eq_trace["SourceDocuments"] = "; ".join(d.doc for d in model.documents if d.doc) or "no especificado"
        self._pset(equip, "GA2M_Traceability", eq_trace)
        if revision_delta is not None:
            summary_txt = "; ".join(c.message for c in revision_delta.changes[:15])[:2000]
            self._pset(equip, "GA2M_RevisionDiff", {
                "PreviousRevision": revision_delta.rev_a,
                "CurrentRevision": revision_delta.rev_b,
                "HasEngineeringChanges": bool(revision_delta.changes),
                "RootCauseCount": revision_delta.n_root_causes,
                "TotalChangeCount": len(revision_delta.all_changes()),
                "PendingCount": len(revision_delta.pending),
                "AdministrativeCount": len(revision_delta.administrative),
                "Summary": summary_txt or "Sin cambios de ingeniería",
            })
        stabilize(f, tag)
        return f

    _ports: list



def _unit_vec(v: Any) -> np.ndarray:
    arr = np.asarray(v, float)
    nrm = float(np.linalg.norm(arr))
    return arr / nrm if nrm > 1e-9 else np.array([0.0, 0.0, 1.0])


def _txt(q: S.Quantity) -> str | None:
    if q.value is None:
        return None
    return f"{q.value:g} {q.unit or ''}".strip()


def write_ifc(model: EquipmentModel, path: str | Path | None = None, *, schema: str = "IFC4",
              geometry: str = "parametric", origin: str = "datum", timestamp: str | None = None,
              assembly: Assembly | None = None, fault_report: FaultReport | None = None,
              revision_delta: Any = None, highlight_diff: bool = False,
              previous_assembly: Assembly | None = None) -> ifcopenshell.file:
    w = IfcWriter(schema=schema, geometry=geometry, origin=origin, timestamp=timestamp)
    f = w.build(
        model, assembly, fault_report=fault_report, revision_delta=revision_delta,
        highlight_diff=highlight_diff, previous_assembly=previous_assembly,
    )
    if path is not None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        f.write(str(path))
    return f

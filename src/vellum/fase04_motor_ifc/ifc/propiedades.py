"""Propiedades del IFC: valores con su medida, conjuntos de propiedades y la traza de cada pieza
(``GA2M_Traceability``: documento, página, cajas, ids de palabra, confianza, método, estado, inferidos y faults).

Es la parte de propiedades de ``IfcWriter``; la clase se compone en ``escritor``.
Viene de hack-tc03: ``ga2model/ifc/writer.py`` (bloque «propiedades» de ``IfcWriter``).
"""
from __future__ import annotations

import json
import math
from typing import Any

from vellum.core.contrato import esquema as S
from vellum.core.contrato.esquema import Status
from vellum.core.contrato.faults import Fault

from vellum.core.contrato.guids import stable_guid


class _Propiedades:
    """Métodos de propiedades de ``IfcWriter``. Usa ``self.f`` (el fichero), que pone ``IfcWriter.build``."""


    # ---------------------------------------------------------- propiedades
    _MEASURE = {
        "length": "IfcPositiveLengthMeasure", "mass": "IfcMassMeasure", "pressure": "IfcPressureMeasure",
        "temperature": "IfcThermodynamicTemperatureMeasure", "volume": "IfcVolumeMeasure",
        "angle": "IfcPlaneAngleMeasure", "density": "IfcMassDensityMeasure",
    }

    def _value(self, v: Any) -> Any:
        f = self.f
        if isinstance(v, tuple):  # (tipo IFC, valor)
            return f.create_entity(v[0], v[1])
        if isinstance(v, bool):
            return f.createIfcBoolean(v)
        if isinstance(v, int):
            return f.createIfcInteger(v)
        if isinstance(v, float):
            return f.createIfcReal(v)
        s = str(v)
        return f.createIfcText(s) if len(s) > 255 else f.createIfcLabel(s)

    def _pset(self, element, name: str, props: dict[str, Any]) -> Any:
        f = self.f
        ps = []
        for k, v in props.items():
            if v is None or v == "":
                continue
            ps.append(f.createIfcPropertySingleValue(k, None, self._value(v), None))
        if not ps:
            return None
        pset = f.createIfcPropertySet(stable_guid("tmp", name, element.GlobalId), None, name, None, ps)
        f.createIfcRelDefinesByProperties(stable_guid("tmp-rel", name, element.GlobalId), None, None, None,
                                          [element], pset)
        return pset

    def _quantity(self, q: S.Quantity) -> tuple[str, float] | None:
        if q.si_value is None:
            return None
        dim = q.DIMENSION
        if dim == "length":
            return ("IfcPositiveLengthMeasure", q.si_value * 1000.0) if q.si_value > 0 else ("IfcLengthMeasure",
                                                                                          q.si_value * 1000.0)
        if dim == "angle":
            return ("IfcPlaneAngleMeasure", math.radians(q.si_value))
        if dim in self._MEASURE:
            return (self._MEASURE[dim], float(q.si_value))
        return ("IfcReal", float(q.si_value))

    def _trace_props(self, fields: dict[str, S.Traced], assumptions: list,
                     faults: list[Fault] | None = None, *, include_faults: bool = False) -> dict[str, Any]:
        if not fields and not assumptions and not (include_faults and faults):
            return {}
        docs, pages, methods = [], [], []
        detail: dict[str, Any] = {}
        confs = []
        statuses = []
        inf_rules, inf_grades = [], []
        for p, t in sorted(fields.items()):
            confs.append(t.confidence)
            statuses.append(t.status)
            methods.append(t.method.value)
            src = t.source
            d: dict[str, Any] = {"v": t.value if not isinstance(t.value, float) else round(t.value, 6),
                                 "u": t.unit, "c": round(t.confidence, 3), "m": t.method.value, "s": t.status.value}
            inf = getattr(t, "inference", None)
            if inf is not None:
                d.update({"g": inf.grade, "r": inf.rule_id, "sc": getattr(inf, "scope", None)})
                inf_rules.append(str(inf.rule_id))
                inf_grades.append(f"{p}={inf.grade}")
            if src is not None:
                docs.append(src.doc)
                if src.page is not None:
                    pages.append(str(src.page))
                d.update({"doc": src.doc, "p": src.page, "w": src.word_ids,
                          "b": [[round(b.x0, 1), round(b.y0, 1), round(b.x1, 1), round(b.y1, 1)] for b in src.boxes]})
            detail[p] = d
        inferred = sorted({a.path for a in assumptions} | {p for p, t in fields.items() if getattr(t, "inference", None) is not None})
        if statuses and all(s in (Status.VALIDATED, Status.CORRECTED) for s in statuses):
            vstatus = Status.VALIDATED.value
        elif any(s == Status.CORRECTED for s in statuses):
            vstatus = "parcial"
        else:
            vstatus = Status.DRAFT.value
        uniq = lambda xs: "; ".join(dict.fromkeys(xs))  # noqa: E731
        out: dict[str, Any] = {
            "SourceDocuments": uniq(docs), "SourcePages": uniq(pages),
            "ConfidenceMin": ("IfcNormalisedRatioMeasure", float(min(confs))) if confs else None,
            "ConfidenceMean": ("IfcNormalisedRatioMeasure", float(sum(confs) / len(confs))) if confs else None,
            "Methods": uniq(methods), "ValidationStatus": vstatus,
            "FieldCount": len(fields), "InferredFields": "; ".join(inferred),
            "InferenceRules": uniq(inf_rules) or None, "InferenceGrades": "; ".join(inf_grades) or None,
            "Fields": ("IfcText", json.dumps(detail, ensure_ascii=False, sort_keys=True, default=str)),
            "SchemaVersion": S.SCHEMA_VERSION,
        }
        if include_faults:
            flts = faults or []
            out["FaultCount"] = len(flts)
            out["BlockingFaultCount"] = sum(
                1 for flt in flts if flt.severity.value == "bloqueante" and flt.status.value == "abierto"
            )
            if flts:
                payload = [
                    {"id": flt.id, "kind": flt.kind.value, "severity": flt.severity.value,
                     "field": flt.field, "rule": flt.rule, "message": flt.message, "status": flt.status.value}
                    for flt in flts
                ]
                out["Faults"] = ("IfcText", json.dumps(payload, ensure_ascii=False, sort_keys=True))
        return out

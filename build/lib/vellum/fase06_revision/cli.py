"""Línea de comandos de la fase 06 (``python -m vellum revision …``): comparar dos revisiones de un equipo.

    diff     A.json B.json [--json]                    diff semántico (cambios por causa raíz, pendientes, admin.)
    ifcdiff  OLD.ifc NEW.ifc [--json] [--check] …      IFC↔IFC con IfcDiff, geometría incluida (extra ``delta``)
    summary  A.json B.json [--pdf F]                   resumen ejecutivo: disciplinas, horas y coste

``A.json`` y ``B.json`` son ``EquipmentModel`` o el JSON definitivo del contrato (capa B); si al lado hay
``<nombre>.lecturas.json`` (capa A), se usa para la trazabilidad.

Viene de hack-tc03: ``diff``, ``ifcdiff`` y ``summary`` de ``ga2model/cli.py``. ``summary --bcf`` no está: el BCF
necesita la geometría del motor IFC (fase 04) y lo escribe el tramo IFC del orquestador junto al IFC de cambios.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from vellum.core.contrato import esquema as S


def _load(p: str) -> S.EquipmentModel:
    path = Path(p)
    text = path.read_text(encoding="utf-8")
    data = json.loads(text)
    if isinstance(data, dict) and str(data.get("schema", "")).startswith("ga2model.model/"):
        from vellum.core.contrato.capas.compat import to_equipment_model

        lecturas = path.with_name(path.name.replace(".modelo.json", ".lecturas.json"))
        readings = json.loads(lecturas.read_text(encoding="utf-8")) if lecturas != path and lecturas.exists() else None
        return to_equipment_model(data, readings)
    return S.EquipmentModel.model_validate_json(text)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vellum revision", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("diff", help="diff semántico entre dos revisiones del JSON")
    s.add_argument("a")
    s.add_argument("b")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("ifcdiff", help="IFC↔IFC con IfcDiff (incluye geometría)")
    s.add_argument("old")
    s.add_argument("new")
    s.add_argument("--json", action="store_true")
    s.add_argument("--relationships", nargs="+", help="attributes geometry property type classification")
    s.add_argument("--filter", help='consulta de ifcopenshell.util.selector, p. ej. "IfcPipeFitting"')
    s.add_argument("--check", action="store_true", help="sale con 1 si hay diferencias (regresión)")
    s.add_argument("--with-traceability", action="store_true",
                   help="cuenta también los psets de procedencia (tolerancias.yaml: ifcdiff.psets_procedencia)")
    s.add_argument("--ignore-pset", action="append", default=[], metavar="PSET",
                   help="pset que no cuenta como cambio (repetible), además de los de procedencia")
    s = sub.add_parser("summary", help="resumen ejecutivo del cambio de revisión")
    s.add_argument("a")
    s.add_argument("b")
    s.add_argument("--pdf")
    a = ap.parse_args(argv)

    if a.cmd == "diff":
        from .delta import diff

        d = diff(_load(a.a), _load(a.b))
        print(d.model_dump_json(indent=1) if a.json else d.to_markdown())
    elif a.cmd == "ifcdiff":
        from .delta.ifc_completo import DEFAULT_RELATIONSHIPS, ifcdiff

        r = ifcdiff(a.old, a.new, a.relationships or DEFAULT_RELATIONSHIPS, filter_elements=a.filter,
                    include_traceability=a.with_traceability, ignore_psets=a.ignore_pset)
        print(json.dumps(r.to_dict(), ensure_ascii=False, indent=1, default=str) if a.json else r.to_markdown())
        return 1 if a.check and not r.empty else 0
    elif a.cmd == "summary":
        from .delta import diff, summarize

        ma, mb = _load(a.a), _load(a.b)
        s = summarize(diff(ma, mb), mb, ma)
        print(s.to_markdown())
        if a.pdf:
            from .delta.impacto import export_one_page_pdf

            export_one_page_pdf(s, a.pdf)
    return 0

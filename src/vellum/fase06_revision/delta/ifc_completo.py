"""Diff IFC↔IFC completo con IfcDiff (geometría incluida).

``diff_ifc`` (semantica.py) compara por GlobalId colocación y psets, pero no ve un
cambio de geometría que no mueva el elemento (p. ej. una boquilla que cambia de
NPS o de proyección). IfcDiff, la herramienta oficial de IfcOpenShell, compara
además la forma teselada de cada elemento.

Usos:

* **Revisiones**: qué elementos del IFC de rev1 cambian en el de rev2.
* **Regresión del motor**: mismo JSON → mismo IFC. Con ``--check`` la CLI sale
  con código 1 si hay diferencias.

Trazabilidad: IfcDiff compara *todas* las propiedades, y los psets de
procedencia (``GA2M_Traceability``: documento, páginas, cajas, confianzas,
métodos) cambian en casi todos los elementos entre dos revisiones porque cada
una sale de un PDF distinto. Son procedencia, no ingeniería: por defecto un
elemento cuyo único cambio está en ellos no cuenta como cambiado. La lista está
en ``tolerancias.yaml`` (``ifcdiff.psets_procedencia``); ``ignore_psets`` añade
otros y ``include_traceability=True`` (``--with-traceability``) no ignora ninguno.

``container`` y ``aggregate`` no se piden: IfcDiff los compara con ``!=`` entre
entidades de dos ficheros distintos, y la estructura ya la cubre ``diff_ifc``.

Viene de hack-tc03: ``ga2model/diff/ifc_full.py``.
"""
from __future__ import annotations

import contextlib
import io
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_RELATIONSHIPS = ("attributes", "geometry", "property", "type")
_FALLBACK_PSETS = ("GA2M_Traceability",)
_FLAGS = {"attributes_changed": "atributos", "geometry_changed": "geometría", "properties_changed": "propiedades",
          "type_changed": "tipo", "classification_changed": "clasificación", "container_changed": "contenedor",
          "aggregate_changed": "agregación"}
_MAX_CELL = 40


@dataclass
class ElementChange:
    guid: str
    ifc_class: str
    name: str | None
    tag: str | None
    what: list[str]
    properties: list[dict[str, Any]] = field(default_factory=list)


def _cell(v: Any) -> str:
    s = "—" if v is None else str(v)
    s = s.replace("|", "\\|").replace("\n", " ")
    return s if len(s) <= _MAX_CELL else s[:_MAX_CELL - 1] + "…"


@dataclass
class IfcDiffReport:
    added: list[dict[str, Any]] = field(default_factory=list)
    removed: list[dict[str, Any]] = field(default_factory=list)
    changed: list[ElementChange] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.added or self.removed or self.changed)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_markdown(self) -> str:
        if self.empty:
            return "## IfcDiff\n\nSin diferencias."
        out = ["## IfcDiff", "",
               f"Añadidos: {len(self.added)} · Eliminados: {len(self.removed)} · Cambiados: {len(self.changed)}", ""]
        for title, items in (("Añadidos", self.added), ("Eliminados", self.removed)):
            if items:
                out += [f"### {title}", ""]
                out += [f"- {e['ifc_class']} `{e['name']}` ({e['guid']})" for e in items] + [""]
        if self.changed:
            out += ["### Cambiados", "", "| Elemento | Clase | Qué cambia |", "|---|---|---|"]
            out += [f"| {_cell(c.name)} | {c.ifc_class} | {', '.join(c.what)} |" for c in self.changed]
            props = [(c, p) for c in self.changed for p in c.properties]
            if props:
                out += ["", "| Elemento | Pset | Propiedad | Antes | Después |", "|---|---|---|---|---|"]
                out += [f"| {_cell(c.name)} | {p['pset']} | {p['property']} | {_cell(p['before'])} | "
                        f"{_cell(p['after'])} |" for c, p in props]
        return "\n".join(out)


def traceability_psets() -> frozenset[str]:
    """Psets de procedencia de ``tolerancias.yaml`` (``ifcdiff.psets_procedencia``)."""
    import yaml

    from .semantica import TOL_PATH

    cfg = yaml.safe_load(TOL_PATH.read_text(encoding="utf-8")) or {}
    names = (cfg.get("ifcdiff") or {}).get("psets_procedencia") or _FALLBACK_PSETS
    return frozenset(str(n) for n in names)


def _describe(e) -> dict[str, Any]:
    return {"guid": e.GlobalId, "ifc_class": e.is_a(), "name": e.Name, "tag": getattr(e, "Tag", None)}


def _pset_changes(old, new, ignored_psets: frozenset[str]) -> list[dict[str, Any]]:
    import ifcopenshell.util.element as ue

    pa, pb = ue.get_psets(old), ue.get_psets(new)
    rows = []
    for ps in sorted((set(pa) | set(pb)) - ignored_psets):
        da, db = pa.get(ps, {}), pb.get(ps, {})
        if ps not in pa or ps not in pb:  # pset entero añadido o quitado
            rows.append({"pset": ps, "property": "(pset)", "before": "presente" if da else None,
                         "after": "presente" if db else None})
            continue
        for k in sorted((set(da) | set(db)) - {"id"}):
            if da.get(k) != db.get(k):
                rows.append({"pset": ps, "property": k, "before": da.get(k), "after": db.get(k)})
    return rows


def ifcdiff(old, new, relationships: tuple[str, ...] | list[str] = DEFAULT_RELATIONSHIPS,
            filter_elements: str | None = None, include_traceability: bool = False,
            ignore_psets: tuple[str, ...] | list[str] = ()) -> IfcDiffReport:
    """Compara dos IFC (rutas o ``ifcopenshell.file``) con IfcDiff.

    ``filter_elements`` es una consulta de ``ifcopenshell.util.selector``
    (p. ej. ``"IfcPipeFitting"`` para mirar solo boquillas). ``ignore_psets``
    se suma a los psets de procedencia de la configuración.
    """
    try:
        from ifcdiff import IfcDiff
    except ImportError as exc:  # pragma: no cover - depende del entorno
        raise ImportError("Falta ifcdiff: pip install -r requirements.txt (o pip install -e .[diff])") from exc

    from .lectura import open_ifc

    fa = old if not isinstance(old, (str, Path)) else open_ifc(old)
    fb = new if not isinstance(new, (str, Path)) else open_ifc(new)
    d = IfcDiff(fa, fb, list(relationships), is_shallow=False, filter_elements=filter_elements)
    with contextlib.redirect_stdout(io.StringIO()):  # IfcDiff imprime su progreso
        d.diff()

    ignored = frozenset(ignore_psets) | (frozenset() if include_traceability else traceability_psets())
    rep = IfcDiffReport(
        added=sorted((_describe(fb.by_guid(g)) for g in d.added_elements), key=lambda x: (x["name"] or "", x["guid"])),
        removed=sorted((_describe(fa.by_guid(g)) for g in d.deleted_elements),
                       key=lambda x: (x["name"] or "", x["guid"])))
    for g, flags in d.change_register.items():
        e = fb.by_guid(g)
        props: list[dict[str, Any]] = []
        if flags.get("properties_changed"):
            props = _pset_changes(fa.by_guid(g), e, ignored)
        what = [_FLAGS.get(k, k) for k, v in flags.items()
                if v and not (k == "properties_changed" and not props)]
        if what:  # solo procedencia → no es un cambio de ingeniería
            rep.changed.append(ElementChange(**_describe(e), what=what, properties=props))
    rep.changed.sort(key=lambda c: (c.name or "", c.guid))
    return rep

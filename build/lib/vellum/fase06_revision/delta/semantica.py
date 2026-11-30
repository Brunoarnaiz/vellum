"""Diff semántico entre dos revisiones del JSON canónico de un equipo.

* Empareja por clave: marca de boquilla y ruta de campo.
* Compara en SI con tolerancia por dimensión y por campo (``tolerancias.yaml``).
* Clasifica: modificado, añadido, eliminado, renombrado (misma geometría,
  otra marca: no es baja + alta) y administrativo (letra de revisión, fechas,
  firmas, notas: se listan aparte y no cuentan como cambio de ingeniería).
* **Cero falsos positivos**: rev contra sí misma da cero cambios
  (idempotencia); un cambio solo se da por confirmado si ambos lados superan la
  confianza mínima o el localizador visual confirma la zona; si no, queda
  "pendiente de confirmar".
* **Agrupación por causa raíz**: los cambios que la física explica cuelgan de
  su cambio primario ("Faldón +150 mm → 10 elevaciones +150 mm" es un cambio,
  no once). Si una boquilla se ha movido además de arrastrarse, se informa su
  desplazamiento propio (``intrinsic_delta``).

Viene de hack-tc03: ``ga2model/diff/semantic.py``.
"""
from __future__ import annotations

import fnmatch
import hashlib
import itertools
import math
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from pydantic import BaseModel, Field

from vellum.core.contrato import fisica as PH
from vellum.core.contrato import esquema as S
from vellum.core.contrato import unidades as U
from vellum.core.contrato.esquema import EquipmentModel, Quantity, Source, Traced, mm

TOL_PATH = Path(__file__).with_name("tolerancias.yaml")

# Etiquetas legibles por campo
LABELS = {
    "elevation": "elevación", "orientation": "orientación", "projection": "proyección",
    "radial_offset": "distancia al eje", "size": "tamaño", "rating": "clase", "facing": "cara",
    "service": "servicio", "schedule": "schedule", "flange_type": "tipo de brida", "location": "ubicación",
    "position_x": "posición X", "position_y": "posición Y", "direction": "dirección",
    "inside_diameter": "diámetro interior", "outside_diameter": "diámetro exterior", "thickness": "espesor",
    "tangent_length": "longitud entre tangentes", "length": "longitud", "height": "altura", "type": "tipo",
    "empty": "peso en vacío", "operating": "peso en operación", "test": "peso en prueba",
    "shipping": "peso de transporte", "design_pressure": "presión de diseño",
    "design_temperature": "temperatura de diseño", "material_shell": "material de envolvente",
    "material_heads": "material de fondos", "corrosion_allowance": "sobreespesor de corrosión",
    "capacity": "capacidad", "test_pressure": "presión de prueba", "axis_height": "altura del eje",
    "letter": "letra de revisión", "date": "fecha de revisión", "description": "descripción de la revisión",
    "drawing_number": "número de plano", "purchase_order": "pedido", "drawn_by": "dibujado por",
    "checked_by": "revisado por", "approved_by": "aprobado por", "notes": "nota",
}
ELEMENT_LABELS = {"SHELL": "Envolvente", "SKIRT": "Faldón", "TOP_HEAD": "Fondo superior",
                  "BOTTOM_HEAD": "Fondo inferior", "WEIGHTS": "Pesos", "DESIGN": "Diseño", "COG": "Centro de gravedad",
                  "LEGS": "Patas", "SADDLES": "Silletas", "PACKAGE": "Conjunto", "CONVENTIONS": "Convenciones",
                  "PLATFORMS": "Plataformas", "TITLE": "Título", "TAG": "TAG", "EQUIPMENT_TYPE": "Tipo de equipo"}


# --------------------------------------------------------------------------
# Tolerancias
# --------------------------------------------------------------------------
class Tolerances(BaseModel):
    version: str = "1.0"
    por_dimension: dict[str, dict[str, Any]]
    por_campo: dict[str, dict[str, float]] = Field(default_factory=dict)
    confianza_minima: float = 0.6
    minimo_desplazamiento_comun: int = 3

    @classmethod
    @lru_cache(maxsize=1)
    def default(cls) -> "Tolerances":
        return cls.model_validate(yaml.safe_load(TOL_PATH.read_text(encoding="utf-8")))

    def threshold(self, path: str, dimension: str, value_display: float) -> float:
        base = dict(self.por_dimension.get(dimension, {"abs": 0.0, "rel": 0.0}))
        g = re.sub(r"nozzles\[[^\]]+\]", "nozzles[*]", path)
        for pat, over in self.por_campo.items():
            if fnmatch.fnmatchcase(g, pat):
                base.update(over)
        return max(float(base.get("abs", 0.0)), float(base.get("rel", 0.0)) * abs(value_display))


# --------------------------------------------------------------------------
# Modelo de salida
# --------------------------------------------------------------------------
class Change(BaseModel):
    id: str
    kind: str  # modified | added | removed | renamed | administrative
    change_type: str  # catálogo: nozzle_moved, nozzle_added, skirt_height, weights...
    element: str  # NOZZLE:N3, SHELL, SKIRT...
    field: str | None = None
    path: str | None = None
    before: Any = None
    after: Any = None
    unit: str | None = None
    delta: float | None = None  # en unidad de presentación
    intrinsic_delta: float | None = None  # descontado el arrastre por cambios primarios
    delta_pct: float | None = None
    message: str
    confidence_a: float | None = None
    confidence_b: float | None = None
    status: str = "confirmado"  # confirmado | pendiente
    source_a: Source | None = None
    source_b: Source | None = None
    derived: list["Change"] = Field(default_factory=list)
    primary_id: str | None = None
    explanation: str | None = None
    disciplines: list[str] = Field(default_factory=list)

    def flat(self) -> list["Change"]:
        return [self] + [d for c in self.derived for d in c.flat()]

    def as_record(self, root_type: str | None = None) -> dict[str, Any]:
        """Formato para métricas del scoreboard (``root_type`` = tipo del cambio primario)."""
        return {"element": self.element, "field": self.field, "kind": self.kind, "change_type": self.change_type,
                "root_type": root_type or self.change_type,
                "delta": self.intrinsic_delta if self.intrinsic_delta is not None else self.delta,
                "primary": self.primary_id is None, "status": self.status}


class RevisionDelta(BaseModel):
    tag: str
    rev_a: str
    rev_b: str
    tolerances_version: str
    changes: list[Change] = Field(default_factory=list)  # primarios (con derivados dentro)
    administrative: list[Change] = Field(default_factory=list)
    pending: list[Change] = Field(default_factory=list)  # sin confianza suficiente

    def all_changes(self, include_pending: bool = False) -> list[Change]:
        out = [d for c in self.changes for d in c.flat()]
        if include_pending:
            out += [d for c in self.pending for d in c.flat()]
        return out

    def records(self, include_pending: bool = False) -> list[dict[str, Any]]:
        out = []
        roots = self.changes + (self.pending if include_pending else [])
        for r in roots:
            if r.change_type == "common_shift":  # agrupador sintético: sus hijos cuentan por sí mismos
                out += [d.as_record() for d in r.derived]
                continue
            out.append(r.as_record())
            out += [d.as_record(r.change_type) for d in r.derived]
        return out

    @property
    def n_root_causes(self) -> int:
        return len(self.changes)

    def is_empty(self) -> bool:
        return not self.changes and not self.pending

    def to_markdown(self) -> str:
        lines = [f"### Cambios {self.tag}: rev {self.rev_a} → rev {self.rev_b}", "",
                 f"{len(self.changes)} cambios por causa raíz "
                 f"({len(self.all_changes())} en total con derivados); "
                 f"{len(self.pending)} pendientes de confirmar; {len(self.administrative)} administrativos.", ""]
        for c in self.changes:
            lines.append(f"- **{c.message}**")
            for d in c.derived:
                lines.append(f"  - ↳ {d.message}")
        if self.pending:
            lines += ["", "**Pendientes de confirmar (confianza baja)**"] + [f"- {c.message}" for c in self.pending]
        if self.administrative:
            lines += ["", "**Administrativos**"] + [f"- {c.message}" for c in self.administrative]
        return "\n".join(lines)


# --------------------------------------------------------------------------
# Utilidades
# --------------------------------------------------------------------------
def _display(t: Traced) -> tuple[Any, str | None, str | None]:
    """(valor en unidad de presentación, unidad, dimensión) o (valor, None, None) si no es cantidad."""
    if isinstance(t, Quantity):
        if t.si_value is None:
            return None, None, None
        if (t.unit or "").lower() == "in" and t.DIMENSION is None:  # NPS
            return round(U.from_si(t.si_value, "in"), 6), '"', "nps"
        dim = t.DIMENSION or U.dimension_of(t.unit) or "dimensionless"
        v, unit = U.si_to_display(t.si_value, dim)
        return v, unit, dim
    v = t.value
    if hasattr(v, "value"):
        v = v.value
    return v, None, None


def _norm_text(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v).strip().upper()).replace("º", "°")


def _equal(path: str, a: Traced, b: Traced, tol: Tolerances) -> tuple[bool, float | None]:
    va, ua, da = _display(a)
    vb, ub, db = _display(b)
    if va is None and vb is None:
        return True, None
    if va is None or vb is None:
        return False, None
    if da is not None and isinstance(va, (int, float)) and isinstance(vb, (int, float)):
        if da == "nps":
            return abs(va - vb) < 1e-6, vb - va
        delta = float(vb) - float(va)
        if da == "angle":
            delta = (delta + 180.0) % 360.0 - 180.0
        thr = tol.threshold(path, da, float(va))
        return abs(delta) <= thr + 1e-9, delta
    if isinstance(va, (int, float)) and isinstance(vb, (int, float)) and not isinstance(va, bool):
        return va == vb, float(vb) - float(va)
    return _norm_text(va) == _norm_text(vb), None


def change_type_for(path: str, kind: str) -> str:
    if kind in ("added", "removed", "renamed"):
        return f"nozzle_{kind}"
    g = re.sub(r"nozzles\[[^\]]+\]", "nozzles[*]", path)
    if g.startswith("nozzles[*]."):
        f = g.split(".", 1)[1]
        if f in ("elevation", "orientation", "projection", "radial_offset", "position_x", "position_y", "location",
                 "direction"):
            return "nozzle_moved"
        if f == "size":
            return "nozzle_size"
        if f == "rating":
            return "nozzle_class"
        return "nozzle_data"
    if g.startswith(("support.skirt.height", "support.legs.height", "support.saddles.axis_height")):
        return "skirt_height"
    if g.startswith("support."):
        return "support"
    if g == "shell.tangent_length" or re.match(r"shell\.sections\[\*\]\.length", g):
        return "shell_length"
    if g in ("shell.inside_diameter", "shell.outside_diameter") or re.match(r"shell\.sections\[\*\]\.inside_diam", g):
        return "diameter"
    if g.endswith("head.type") or g.endswith("head.crown_radius") or g.endswith("head.knuckle_radius"):
        return "head_type"
    if g.startswith(("shell.", "top_head.", "bottom_head.")):
        return "thickness" if g.endswith("thickness") else "shell_other"
    if g.startswith("weights."):
        return "weights"
    if g.startswith("design.capacity"):
        return "capacity"
    if g.startswith("design."):
        return "design_conditions"
    if g.startswith("cog."):
        return "cog"
    if g.startswith("platforms"):
        return "platforms"
    if g.startswith("package."):
        return "package"
    return "other"


def _fmt(v: Any, unit: str | None) -> str:
    if isinstance(v, float):
        s = f"{v:.3f}".rstrip("0").rstrip(".") if abs(v) < 100 else f"{v:.0f}"
        s = s.replace(".", ",")
    else:
        s = str(v)
    if unit == '"':
        return f'{s}"'
    if unit == "°":
        return f"{s}°"
    return f"{s} {unit}".strip() if unit else s


def _signed(v: float, unit: str | None) -> str:
    s = _fmt(abs(v), unit)
    return ("+" if v >= 0 else "−") + s


def _who(element: str) -> str:
    if element.startswith("NOZZLE:"):
        return element.split(":", 1)[1]
    if element.startswith("PLATFORM:"):
        return f"Plataforma {int(element.split(':', 1)[1]) + 1}"
    return ELEMENT_LABELS.get(element, element.replace("_", " ").capitalize())


def _message(c: Change) -> str:
    who = _who(c.element)
    lab = LABELS.get(c.field or "", (c.field or "").replace("_", " "))
    if c.kind == "administrative":
        if c.before is None:
            return f"{(lab or c.path or '').capitalize()} nueva: {c.after} (administrativo)"
        return f"{lab.capitalize() if lab else c.path}: {c.before} → {c.after} (administrativo)"
    if c.change_type == "nozzle_moved" and c.delta is not None:
        verb = {"elevation": "se desplaza", "orientation": "gira", "projection": "cambia la proyección",
                "radial_offset": "se desplaza radialmente"}.get(c.field or "", "cambia")
        axis = {"elevation": " en elevación", "orientation": " en orientación"}.get(c.field or "", "")
        extra = ""
        if c.intrinsic_delta is not None and abs(c.intrinsic_delta - c.delta) > 1e-6:
            extra = f"; propio {_signed(c.intrinsic_delta, c.unit)}, resto arrastrado"
        return (f"{who} {verb} {_signed(c.delta, c.unit)}{axis} "
                f"({_fmt(c.before, c.unit)} → {_fmt(c.after, c.unit)}{extra})")
    if c.delta is not None and c.unit is not None and isinstance(c.before, (int, float)):
        pct = f", {c.delta_pct:+.1f} %".replace(".", ",") if c.delta_pct is not None and c.unit not in ("°",) else ""
        return f"{who}: {lab} {_signed(c.delta, c.unit)} ({_fmt(c.before, c.unit)} → {_fmt(c.after, c.unit)}{pct})"
    return f"{who}: {lab} {_fmt(c.before, c.unit)} → {_fmt(c.after, c.unit)}"


def _cid(*parts: Any) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:12]


# --------------------------------------------------------------------------
# Emparejamiento de boquillas (renombrados)
# --------------------------------------------------------------------------
_GEOM_FIELDS = ("elevation", "orientation", "projection", "radial_offset", "position_x", "position_y")


def _nozzle_signature_distance(a: S.Nozzle, b: S.Nozzle, tol: Tolerances, ma: EquipmentModel | None = None,
                                mb: EquipmentModel | None = None) -> float | None:
    """Distancia entre dos boquillas si podrían ser la misma con otra marca; None si no.

    Las elevaciones se comparan respecto a la TL inferior (no al datum), para
    que un renombrado coincidente con un cambio de faldón se siga reconociendo.
    """
    for f in ("size", "rating", "location"):
        ok, _ = _equal(f"nozzles[X].{f}", getattr(a, f), getattr(b, f), tol)
        if not ok:
            return None
    dist = 0.0
    seen = 0
    for f in _GEOM_FIELDS:
        ta, tb = getattr(a, f), getattr(b, f)
        if ta.value is None and tb.value is None:
            continue
        if ta.value is None or tb.value is None:
            return None
        if f == "elevation" and ma is not None and mb is not None:
            ea, eb = PH.nozzle_absolute_elevation(ma, a), PH.nozzle_absolute_elevation(mb, b)
            if ea is not None and eb is not None:
                d = eb - ea
                if abs(d) > tol.threshold("nozzles[X].elevation", "length", ea):
                    return None
                dist += abs(d)
                seen += 1
                continue
        ok, d = _equal(f"nozzles[X].{f}", ta, tb, tol)
        if not ok:
            return None
        dist += abs(d or 0.0)
        seen += 1
    return dist if seen else None


def match_nozzles(a: EquipmentModel, b: EquipmentModel, tol: Tolerances) -> tuple[dict[str, str], list[str],
                                                                                   list[str]]:
    """{marca_a: marca_b} para comunes y renombradas; listas de eliminadas y añadidas."""
    ka, kb = [n.key for n in a.nozzles], [n.key for n in b.nozzles]
    pairs = {k: k for k in ka if k in kb}
    removed = [k for k in ka if k not in kb]
    added = [k for k in kb if k not in ka]
    # marca reutilizada: la boquilla de rev1 sigue existiendo con otra marca y la marca antigua es otra boquilla
    for k in list(pairs):
        if _nozzle_signature_distance(a.nozzle(k), b.nozzle(k), tol, a, b) is not None:
            continue
        twin = next((n for n in added if _nozzle_signature_distance(a.nozzle(k), b.nozzle(n), tol, a, b) == 0.0),
                    None)
        if twin is not None:
            del pairs[k]
            pairs[k] = twin
            added.remove(twin)
            added.append(k)
    cands = []
    for r in removed:
        for n in added:
            d = _nozzle_signature_distance(a.nozzle(r), b.nozzle(n), tol, a, b)
            if d is not None:
                cands.append((d, r, n))
    for d, r, n in sorted(cands):
        if r in removed and n in added:
            pairs[r] = n
            removed.remove(r)
            added.remove(n)
    # renombrado y además movido: mismo tamaño, clase, ubicación y servicio (no vacío), sin otra candidata
    for r in list(removed):
        na = a.nozzle(r)
        if not na.service.value:
            continue
        twins = [n for n in added if _same_identity(na, b.nozzle(n), tol)]
        olds = [x for x in removed if _same_identity(a.nozzle(x), b.nozzle(twins[0]), tol)] if len(twins) == 1 else []
        if len(twins) == 1 and olds == [r]:
            pairs[r] = twins[0]
            removed.remove(r)
            added.remove(twins[0])
    return pairs, removed, added


def _same_identity(x: S.Nozzle, y: S.Nozzle, tol: Tolerances) -> bool:
    """Misma boquilla con otra marca: tamaño, ubicación y servicio iguales (la clase puede cambiar)."""
    for f in ("size", "location", "service"):
        ok, _ = _equal(f"nozzles[X].{f}", getattr(x, f), getattr(y, f), tol)
        if not ok:
            return False
    return bool(x.service.value)


# --------------------------------------------------------------------------
# Diff
# --------------------------------------------------------------------------
_SKIP_FIELDS = {"mark"}


def diff(a: EquipmentModel, b: EquipmentModel, tol: Tolerances | None = None,
         visual_confirmations: set[str] | None = None, group: bool = True) -> RevisionDelta:
    tol = tol or Tolerances.default()
    vis = visual_confirmations or set()
    out = RevisionDelta(tag=b.tag_value, rev_a=a.rev, rev_b=b.rev, tolerances_version=tol.version)
    fa, fb = S.flatten(a), S.flatten(b)
    pairs, removed, added = match_nozzles(a, b, tol)

    changes: list[Change] = []

    def add_change(kind: str, path: str, ta: Traced | None, tb: Traced | None, element: str,
                   field: str | None, delta: float | None, ctype: str | None = None) -> None:
        va, ua, _ = _display(ta) if ta is not None else (None, None, None)
        vb, ub, _ = _display(tb) if tb is not None else (None, None, None)
        unit = ub or ua
        pct = None
        if delta is not None and isinstance(va, (int, float)) and va not in (0, None) and unit not in ("°", '"'):
            pct = 100.0 * delta / abs(float(va))
        ct = ctype or ("administrative" if kind == "administrative" else change_type_for(path, kind))
        c = Change(id=_cid(b.tag_value, a.rev, b.rev, kind, path), kind=kind, change_type=ct, element=element,
                   field=field, path=path, before=va, after=vb, unit=unit,
                   delta=None if delta is None else round(delta, 6), delta_pct=None if pct is None else round(pct, 4),
                   message="", confidence_a=None if ta is None else ta.confidence,
                   confidence_b=None if tb is None else tb.confidence,
                   source_a=None if ta is None else ta.source, source_b=None if tb is None else tb.source)
        conf_ok = min(c.confidence_a if c.confidence_a is not None else 1.0,
                      c.confidence_b if c.confidence_b is not None else 1.0) >= tol.confianza_minima
        c.status = "confirmado" if (conf_ok or path in vis or c.element in vis) else "pendiente"
        c.message = _message(c)
        changes.append(c)

    # campos del equipo (no boquillas)
    for path in sorted(set(fa) | set(fb)):
        if path.startswith("nozzles["):
            continue
        ta, tb = fa.get(path), fb.get(path)
        if ta is None and tb is None:
            continue
        if ta is not None and tb is not None:
            same, delta = _equal(path, ta, tb, tol)
        else:
            same = (ta or tb).value is None
            delta = None
        if same:
            continue
        field = path.rsplit(".", 1)[-1]
        field = re.sub(r"\[\d+\]$", "", field)
        kind = "administrative" if S.is_admin_path(path) else "modified"
        add_change(kind, path, ta, tb, S.element_key(path), field, delta)

    # boquillas emparejadas
    for ma, mb in pairs.items():
        na, nb = a.nozzle(ma), b.nozzle(mb)
        if ma != mb:
            c = Change(id=_cid(b.tag_value, a.rev, b.rev, "renamed", ma, mb), kind="renamed",
                       change_type="nozzle_renamed", element=f"NOZZLE:{mb}", field="mark", path=f"nozzles[{mb}].mark",
                       before=ma, after=mb, message=f"La boquilla {ma} pasa a llamarse {mb} (misma geometría)",
                       confidence_a=na.mark.confidence, confidence_b=nb.mark.confidence,
                       source_a=na.mark.source, source_b=nb.mark.source)
            c.status = "confirmado" if min(na.mark.confidence, nb.mark.confidence) >= tol.confianza_minima \
                else "pendiente"
            changes.append(c)
        for fname in S.Nozzle.model_fields:
            if fname in _SKIP_FIELDS:
                continue
            ta, tb = getattr(na, fname), getattr(nb, fname)
            if not isinstance(ta, Traced):
                if ta != tb:
                    add_change("modified", f"nozzles[{mb}].{fname}", None, None, f"NOZZLE:{mb}", fname, None)
                continue
            same, delta = _equal(f"nozzles[{mb}].{fname}", ta, tb, tol)
            if not same:
                add_change("modified", f"nozzles[{mb}].{fname}", ta, tb, f"NOZZLE:{mb}", fname, delta)

    for m in removed:
        n = a.nozzle(m)
        c = Change(id=_cid(b.tag_value, a.rev, b.rev, "removed", m), kind="removed", change_type="nozzle_removed",
                   element=f"NOZZLE:{m}", field=None, path=f"nozzles[{m}]", before=_nozzle_desc(n), after=None,
                   message=f"Se elimina la boquilla {m} ({_nozzle_desc(n)})", confidence_a=n.mark.confidence,
                   source_a=n.mark.source)
        c.status = "confirmado" if n.mark.confidence >= tol.confianza_minima else "pendiente"
        changes.append(c)
    for m in added:
        n = b.nozzle(m)
        c = Change(id=_cid(b.tag_value, a.rev, b.rev, "added", m), kind="added", change_type="nozzle_added",
                   element=f"NOZZLE:{m}", field=None, path=f"nozzles[{m}]", before=None, after=_nozzle_desc(n),
                   message=f"Nueva boquilla {m} ({_nozzle_desc(n)})", confidence_b=n.mark.confidence,
                   source_b=n.mark.source)
        c.status = "confirmado" if n.mark.confidence >= tol.confianza_minima else "pendiente"
        changes.append(c)

    admin = [c for c in changes if c.kind == "administrative"]
    eng = [c for c in changes if c.kind != "administrative"]
    out.administrative = admin
    roots = group_root_causes(a, b, eng, tol) if group else eng
    out.changes = [c for c in roots if c.status == "confirmado"]
    out.pending = [c for c in roots if c.status != "confirmado"]
    return out


def _nozzle_desc(n: S.Nozzle) -> str:
    parts = []
    if n.size.value is not None:
        parts.append(f'{n.size.value:g}"' if (n.size.unit or "") == "in" else f"DN{n.size.value:g}")
    if n.rating.value is not None:
        parts.append(f"{n.rating.value}#")
    if n.service.value:
        parts.append(str(n.service.value))
    if n.elevation.value is not None:
        parts.append(f"elev. {S.mm(n.elevation):.0f} mm")
    if n.orientation.value is not None:
        parts.append(f"orient. {n.orientation.si_value:g}°")
    return ", ".join(parts)


# --------------------------------------------------------------------------
# Agrupación por causa raíz
# --------------------------------------------------------------------------
def group_root_causes(a: EquipmentModel, b: EquipmentModel, changes: list[Change], tol: Tolerances) -> list[Change]:
    by_id = {c.id: c for c in changes}
    primaries_len: list[tuple[Change, float]] = []  # cambios de longitud que arrastran elevaciones
    for c in changes:
        if c.delta is None or c.unit != "mm":
            continue
        if c.change_type == "skirt_height" and PH.elevations_follow_support(a):
            primaries_len.append((c, c.delta))
        elif c.change_type == "shell_length" and (c.field in ("tangent_length", "length")):
            primaries_len.append((c, c.delta))
    # tangent_length y la suma de tramos no deben contarse dos veces
    if any(c.path == "shell.tangent_length" for c, _ in primaries_len) and any(
            (c.path or "").startswith("shell.sections") for c, _ in primaries_len):
        primaries_len = [(c, d) for c, d in primaries_len if c.path != "shell.tangent_length"]

    attached: set[str] = set()

    def attach(child: Change, parent: Change, why: str) -> None:
        child.primary_id = parent.id
        child.explanation = why
        parent.derived.append(child)
        attached.add(child.id)

    # 1) elevaciones (y CdG, plataformas) arrastradas por faldón / longitud de virola
    movable = [c for c in changes if c.delta is not None and c.unit == "mm" and (
        (c.change_type == "nozzle_moved" and c.field == "elevation") or c.path == "cog.elevation"
        or re.match(r"platforms\[\d+\]\.elevation", c.path or ""))]
    tol_len = tol.threshold("x", "length", 0.0)
    pending_intrinsic: list[Change] = []
    if primaries_len:
        for c in movable:
            best = None
            for r in range(len(primaries_len), 0, -1):
                for combo in itertools.combinations(primaries_len, r):
                    s = sum(d for _, d in combo)
                    if abs(c.delta - s) <= tol_len + 1e-9:
                        best = combo
                        break
                if best:
                    break
            if best:
                parent = max(best, key=lambda x: abs(x[1]))[0]
                names = " + ".join(_who(p.element).lower() + f" {_signed(d, 'mm')}" for p, d in best)
                attach(c, parent, f"arrastrada por {names}")
            else:
                pending_intrinsic.append(c)
        # movimiento propio + arrastre: descontar los primarios que afectan a la boquilla.
        # Faldón (datum en la base): arrastra todo. Virola: solo lo que está por encima del corte,
        # que se estima con las boquillas sin cambio (debajo) y las arrastradas (encima).
        unchanged = [mm(n.elevation) for n in a.nozzles if n.elevation.value is not None and not any(
            c.element == f"NOZZLE:{n.key}" and c.field == "elevation" for c in changes)]
        for c in pending_intrinsic:
            shift = 0.0
            for p, d in primaries_len:
                if p.change_type == "skirt_height":
                    shift += d
                else:
                    explained = [x.before for x in p.derived if isinstance(x.before, (int, float))]
                    below = [u for u in unchanged if u is not None and (not explained or u < min(explained))]
                    cut = max(below) if below else -math.inf
                    if isinstance(c.before, (int, float)) and c.before > cut:
                        shift += d
            if abs(shift) > 0 and abs(c.delta - shift) > tol_len:
                c.intrinsic_delta = round(c.delta - shift, 6)
                c.message = _message(c)

    # 2) desplazamiento común sin causa conocida (cambio de datum o de faldón no leído)
    rest = [c for c in movable if c.id not in attached and c.intrinsic_delta is None]
    buckets: dict[float, list[Change]] = defaultdict(list)
    for c in rest:
        buckets[round(c.delta / max(tol_len, 1e-6)) * max(tol_len, 1e-6)].append(c)
    for d, group in buckets.items():
        if len(group) >= tol.minimo_desplazamiento_comun:
            group.sort(key=lambda c: c.element)
            head = group[0]
            parent = Change(id=_cid("common", head.id, d), kind="modified", change_type="common_shift",
                            element="ELEVATIONS", field="elevation", delta=d, unit="mm",
                            message=f"{len(group)} elevaciones desplazadas {_signed(d, 'mm')} a la vez "
                                    f"(posible cambio de datum o de altura de soporte no leído)",
                            status="confirmado" if all(g.status == "confirmado" for g in group) else "pendiente")
            for g in group:
                attach(g, parent, "desplazamiento común")
            by_id[parent.id] = parent
            changes.append(parent)

    # 3) capacidad, pesos y CdG derivados de geometría
    geo_primary = [c for c in changes if c.change_type in ("skirt_height", "shell_length", "diameter", "head_type",
                                                           "thickness") and c.id not in attached]
    if geo_primary:
        cap_a, cap_b = PH.capacity_m3(a), PH.capacity_m3(b)
        main = max(geo_primary, key=lambda c: abs(c.delta_pct or 0.0) + (10 if c.change_type != "skirt_height" else 0))
        for c in changes:
            if c.id in attached or c in geo_primary:
                continue
            if c.change_type == "capacity" and cap_a and cap_b and c.delta is not None:
                exp = cap_b - cap_a
                if abs(c.delta - exp) <= max(0.03 * abs(exp), 0.05):
                    attach(c, main, f"capacidad recalculada por geometría ({exp:+.2f} m³)")
            elif c.change_type == "weights" and c.delta is not None:
                lo, hi = _expected_weight_delta(a, b, c.field or "")
                if lo is not None and lo <= c.delta <= hi:
                    attach(c, main, f"peso recalculado por geometría (esperado {lo:+.0f} … {hi:+.0f} kg)")
            elif c.change_type == "cog":
                attach(c, main, "consecuencia probable del cambio de geometría")
            elif c.change_type == "nozzle_moved" and c.field == "projection" and c.delta is not None:
                dia = next((g for g in geo_primary if g.change_type == "diameter"), None)
                pref = a.conventions.projection_reference.value
                if dia is not None and dia.delta is not None and pref in (None, S.ProjectionReference.AXIS):
                    exp = dia.delta / 2 if dia.field == "outside_diameter" or dia.field == "inside_diameter" else 0
                    if abs(c.delta - exp) <= tol_len + 1e-9:
                        attach(c, dia, "proyección desde el eje arrastrada por el cambio de diámetro")

    roots = [c for c in changes if c.id not in attached]
    # derivado confirmado bajo primario pendiente: el grupo hereda el peor estado
    for r in roots:
        r.derived.sort(key=lambda d: d.element)
        if r.derived:
            r.message = r.message + f" → {len(r.derived)} cambio(s) derivado(s)"
    order = {"skirt_height": 0, "shell_length": 1, "diameter": 2, "head_type": 3, "common_shift": 4}
    roots.sort(key=lambda c: (order.get(c.change_type, 9), c.element, c.field or ""))
    return roots


def _above_cut(a: EquipmentModel, c: Change, primary: Change) -> bool:
    """Sin el punto de corte de la virola se asume que una boquilla con Δ mayor está por encima."""
    return True


def _expected_weight_delta(a: EquipmentModel, b: EquipmentModel, which: str) -> tuple[float | None, float | None]:
    """Rango físico del cambio de peso que explica un cambio de geometría (kg)."""
    from vellum.core.normas.materiales import steel_density

    wa, wb = PH.steel_weight_kg(a), PH.steel_weight_kg(b)
    if wa is None or wb is None:
        return None, None
    dsteel = wb - wa
    ska, skb = a.support.skirt, b.support.skirt
    if ska is not None and skb is not None and S.mm(ska.height) is not None and S.mm(skb.height) is not None:
        od = S.mm(skb.outside_diameter) or PH.outside_diameter(b) or 0.0
        t = S.mm(skb.thickness) or 10.0
        dsteel += math.pi * od * t * (S.mm(skb.height) - S.mm(ska.height)) / 1e9 * steel_density(
            b.design.material_skirt.value or b.design.material_shell.value)
    ca, cb = PH.capacity_m3(a), PH.capacity_m3(b)
    dv = (cb - ca) if ca is not None and cb is not None else 0.0
    rho = (b.design.fluid_density.si_value or 1000.0)
    margin = max(50.0, 0.3 * abs(dsteel))
    if which == "empty":
        return dsteel - margin, dsteel + margin
    if which == "test":
        exp = dsteel + PH.WATER * dv
        m = max(50.0, 0.3 * abs(exp))
        return exp - m, exp + m
    if which == "operating":
        lo, hi = sorted((dsteel, dsteel + rho * dv))
        return lo - margin, hi + margin
    return None, None


def diff_ifc(ifc_a, ifc_b, pos_tol_mm: float = 1.0) -> dict[str, Any]:
    """Diff IFC↔IFC por GlobalId: añadidos, eliminados, colocación y propiedades cambiadas."""
    import ifcopenshell.util.element as ue
    import ifcopenshell.util.placement as up

    from .lectura import open_ifc

    fa, fb = open_ifc(ifc_a), open_ifc(ifc_b)
    ea = {e.GlobalId: e for e in fa.by_type("IfcElement")}
    eb = {e.GlobalId: e for e in fb.by_type("IfcElement")}
    out: dict[str, Any] = {"added": sorted(e.Name or g for g, e in eb.items() if g not in ea),
                           "removed": sorted(e.Name or g for g, e in ea.items() if g not in eb),
                           "moved": [], "properties": []}
    skip = {"id", "Fields", "ContentHash", "ConfidenceMin", "ConfidenceMean", "SourcePages", "SourceDocuments"}
    for g in sorted(set(ea) & set(eb)):
        x, y = ea[g], eb[g]
        if x.ObjectPlacement is not None and y.ObjectPlacement is not None:
            mx, my = up.get_local_placement(x.ObjectPlacement), up.get_local_placement(y.ObjectPlacement)
            dp = my[:3, 3] - mx[:3, 3]
            if np.linalg.norm(dp) > pos_tol_mm:
                out["moved"].append({"name": y.Name, "guid": g, "delta_mm": np.round(dp, 2).tolist()})
        pa, pb = ue.get_psets(x), ue.get_psets(y)
        for ps in sorted(set(pa) | set(pb)):
            da, db = pa.get(ps, {}), pb.get(ps, {})
            for k in sorted((set(da) | set(db)) - skip):
                if da.get(k) != db.get(k):
                    out["properties"].append({"name": y.Name, "pset": ps, "property": k, "before": da.get(k),
                                              "after": db.get(k)})
    return out

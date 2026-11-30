"""Validadores de ingeniería (B4).

Cada validador comprueba una relación física o normativa entre campos y deja
un aviso legible. El resultado sube o baja la confianza de los campos
implicados y se guarda como señal (``signals["val:<código>"]``) para el
modelo de calibración.

Comprobaciones:

* ``CAPACITY``          volumen calculado vs capacidad declarada
* ``WEIGHT_ORDER``      vacío < operación ≤ prueba
* ``TEST_WEIGHT``       peso de prueba ≈ vacío + 1000·V
* ``STEEL_WEIGHT``      peso en vacío ≥ acero de envolvente y fondos
* ``SHELL_THICKNESS``   espesor ≥ mínimo por presión (ASME VIII-1 UG-27) + corrosión
* ``HEAD_THICKNESS``    ídem en fondos (UG-32: elíptico, toriesférico, semiesférico, cónico)
* ``TEST_PRESSURE``     prueba hidrostática ≈ 1,3 · P (UG-99)
* ``NOZZLE_ENVELOPE``   boquillas dentro de la envolvente y cara fuera del casco
* ``NOZZLE_SPACING``    separación entre cuellos y choque de bridas
* ``STANDARD_SERIES``   tamaño y clase en las series estándar
* ``FLANGE_RATING``     presión de diseño ≤ capacidad P-T de la clase (B16.5)
* ``SLENDERNESS``       relación L/D razonable para el tipo de equipo
* ``POSITIVE``          dimensiones positivas y coherentes
"""
from __future__ import annotations

import math
from typing import Any, Callable

import numpy as np
from pydantic import BaseModel, Field

from vellum.core.contrato import fisica as PH
from vellum.core.contrato import esquema as S
from vellum.core.contrato.esquema import EquipmentModel, EquipmentType, HeadType, NozzleLocation, mm
from vellum.core.normas import bridas as FL
from vellum.core.normas import materiales as MAT
from vellum.core.normas import tuberia as PIPE

SEVERITY_FACTOR = {"error": 0.5, "warning": 0.8, "info": 1.0}
PASS_BONUS = 0.03


class Finding(BaseModel):
    code: str
    severity: str  # error | warning | info
    message: str
    fields: list[str] = Field(default_factory=list)
    values: dict[str, Any] = Field(default_factory=dict)


class ValidationResult(BaseModel):
    tag: str
    findings: list[Finding] = Field(default_factory=list)
    passed: dict[str, list[str]] = Field(default_factory=dict)  # código -> campos que respalda
    skipped: list[str] = Field(default_factory=list)

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "error"]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "warning"]

    def to_markdown(self) -> str:
        icon = {"error": "❌", "warning": "⚠️", "info": "ℹ️"}
        lines = [f"### Validadores de ingeniería — {self.tag}", "",
                 f"{len(self.passed)} comprobaciones superadas · {len(self.warnings)} avisos · "
                 f"{len(self.errors)} errores · {len(self.skipped)} sin datos suficientes", ""]
        lines += [f"- {icon[f.severity]} **{f.code}** — {f.message}" for f in self.findings]
        return "\n".join(lines)


_CHECKS: list[Callable[[EquipmentModel, ValidationResult], None]] = []


def _check(fn):
    _CHECKS.append(fn)
    return fn


def _add(res: ValidationResult, code: str, severity: str, msg: str, fields: list[str], **values: Any) -> None:
    res.findings.append(Finding(code=code, severity=severity, message=msg, fields=fields,
                                values={k: (round(v, 4) if isinstance(v, float) else v) for k, v in values.items()}))


def _ok(res: ValidationResult, code: str, fields: list[str]) -> None:
    res.passed.setdefault(code, []).extend(fields)


def _skip(res: ValidationResult, code: str) -> None:
    res.skipped.append(code)


def _is_vessel(m: EquipmentModel) -> bool:
    return m.etype not in (EquipmentType.PUMP, EquipmentType.COMPRESSOR)


@_check
def capacity(m: EquipmentModel, res: ValidationResult) -> None:
    v = PH.capacity_m3(m)
    cap = m.design.capacity.si_value
    if v is None or cap is None or not _is_vessel(m):
        return _skip(res, "CAPACITY")
    err = abs(v - cap) / cap
    f = ["design.capacity", "shell.inside_diameter", "shell.tangent_length"]
    if err <= 0.05:
        return _ok(res, "CAPACITY", f)
    sev = "warning" if err <= 0.15 else "error"
    _add(res, "CAPACITY", sev, f"Capacidad declarada {cap:.2f} m³ frente a {v:.2f} m³ calculados "
                               f"({100 * err:.1f} % de diferencia)", f, declared=cap, computed=v)


@_check
def weight_order(m: EquipmentModel, res: ValidationResult) -> None:
    e, o, t = (m.weights.empty.si_value, m.weights.operating.si_value, m.weights.test.si_value)
    f = ["weights.empty", "weights.operating", "weights.test"]
    if e is None or (o is None and t is None):
        return _skip(res, "WEIGHT_ORDER")
    bad = []
    if o is not None and not e < o:
        bad.append(f"vacío ({e:.0f}) ≥ operación ({o:.0f})")
    if o is not None and t is not None and not o <= t * 1.0001 and m.etype != EquipmentType.STORAGE_TANK:
        bad.append(f"operación ({o:.0f}) > prueba ({t:.0f})")
    if t is not None and not e < t:
        bad.append(f"vacío ({e:.0f}) ≥ prueba ({t:.0f})")
    if bad:
        return _add(res, "WEIGHT_ORDER", "error", "Orden de pesos incoherente: " + "; ".join(bad), f)
    _ok(res, "WEIGHT_ORDER", f)


@_check
def test_weight(m: EquipmentModel, res: ValidationResult) -> None:
    e, t = m.weights.empty.si_value, m.weights.test.si_value
    v = PH.capacity_m3(m) or m.design.capacity.si_value
    f = ["weights.test", "weights.empty", "design.capacity"]
    if e is None or t is None or v is None:
        return _skip(res, "TEST_WEIGHT")
    exp = e + PH.WATER * v
    err = abs(t - exp) / exp
    if err <= 0.10:
        return _ok(res, "TEST_WEIGHT", f)
    _add(res, "TEST_WEIGHT", "warning" if err <= 0.25 else "error",
         f"Peso de prueba {t:.0f} kg; esperado ≈ vacío + agua = {exp:.0f} kg ({100 * err:.0f} % de diferencia)", f,
         expected=exp, declared=t)


@_check
def steel_weight(m: EquipmentModel, res: ValidationResult) -> None:
    w = PH.steel_weight_kg(m)
    e = m.weights.empty.si_value
    if w is None or e is None or not _is_vessel(m):
        return _skip(res, "STEEL_WEIGHT")
    f = ["weights.empty", "shell.thickness"]
    if e >= 0.85 * w:
        return _ok(res, "STEEL_WEIGHT", f)
    _add(res, "STEEL_WEIGHT", "warning", f"Peso en vacío {e:.0f} kg menor que el acero de envolvente y fondos "
                                         f"(≈ {w:.0f} kg)", f, steel=w, empty=e)


def _design(m: EquipmentModel) -> tuple[float | None, float, float | None, float, float]:
    """(P en MPa, T °C, S en MPa, E, CA mm)."""
    p = m.design.design_pressure.si_value
    t = m.design.design_temperature.si_value
    t = 40.0 if t is None else t
    s = MAT.allowable_stress(m.design.material_shell.value, t)
    e = m.design.joint_efficiency.value or 1.0
    ca = mm(m.design.corrosion_allowance) or 0.0
    return (None if p is None else p / 1e6), t, s, float(e), ca


@_check
def shell_thickness(m: EquipmentModel, res: ValidationResult) -> None:
    P, _, Sa, E, ca = _design(m)
    t = mm(m.shell.thickness)
    d = PH.inside_diameter(m)
    if P is None or Sa is None or t is None or d is None or P <= 0 or not _is_vessel(m):
        return _skip(res, "SHELL_THICKNESS")
    if m.etype == EquipmentType.STORAGE_TANK:
        return _skip(res, "SHELL_THICKNESS")
    R = d / 2 + ca
    treq = P * R / (Sa * E - 0.6 * P) + ca
    f = ["shell.thickness", "design.design_pressure", "design.material_shell"]
    if t + 1e-6 >= treq:
        return _ok(res, "SHELL_THICKNESS", f)
    _add(res, "SHELL_THICKNESS", "error" if t < 0.9 * treq else "warning",
         f"Espesor de envolvente {t:.1f} mm < mínimo por presión {treq:.1f} mm (UG-27, S = {Sa:.0f} MPa)", f,
         required=treq, actual=t)


@_check
def head_thickness(m: EquipmentModel, res: ValidationResult) -> None:
    P, _, Sa, E, ca = _design(m)
    d = PH.inside_diameter(m)
    if P is None or Sa is None or d is None or P <= 0 or m.etype == EquipmentType.STORAGE_TANK or not _is_vessel(m):
        return _skip(res, "HEAD_THICKNESS")
    secs = m.shell.sections
    d_bot = mm(secs[0].inside_diameter) if secs else d
    d_top = (mm(secs[-1].inside_diameter_top) or mm(secs[-1].inside_diameter)) if secs else d
    for pos, h, dd in (("bottom", m.bottom_head, d_bot or d), ("top", m.top_head, d_top or d)):
        D = dd + 2 * ca
        t = mm(h.thickness)
        ht = h.type.value
        if t is None or ht is None:
            continue
        if ht == HeadType.ELLIPSOIDAL_2_1:
            treq = P * D / (2 * Sa * E - 0.2 * P)
        elif ht == HeadType.HEMISPHERICAL:
            treq = P * D / 2 / (2 * Sa * E - 0.2 * P)
        elif ht in (HeadType.TORISPHERICAL_ASME, HeadType.TORISPHERICAL_80_10, HeadType.KLOPPER, HeadType.KORBBOGEN):
            from vellum.core.normas.fondos import TORI_RATIOS

            fc, fk = TORI_RATIOS[ht]
            L, r = mm(h.crown_radius) or fc * D, mm(h.knuckle_radius) or fk * D
            M = 0.25 * (3 + math.sqrt(L / r))
            treq = P * L * M / (2 * Sa * E - 0.2 * P)
        elif ht == HeadType.CONICAL:
            a = math.radians(h.cone_half_angle.si_value or 30.0)
            treq = P * D / (2 * math.cos(a) * (Sa * E - 0.6 * P))
        else:
            continue
        treq += ca
        f = [f"{pos}_head.thickness", "design.design_pressure"]
        if t + 1e-6 >= treq:
            _ok(res, "HEAD_THICKNESS", f)
        else:
            _add(res, "HEAD_THICKNESS", "error" if t < 0.9 * treq else "warning",
                 f"Fondo {'inferior' if pos == 'bottom' else 'superior'}: espesor {t:.1f} mm < mínimo {treq:.1f} mm",
                 f, required=treq, actual=t)


@_check
def test_pressure(m: EquipmentModel, res: ValidationResult) -> None:
    p, tp = m.design.design_pressure.si_value, m.design.test_pressure.si_value
    if p is None or tp is None or p <= 0:
        return _skip(res, "TEST_PRESSURE")
    f = ["design.test_pressure", "design.design_pressure"]
    ratio = tp / p
    if 1.25 <= ratio <= 2.0:
        return _ok(res, "TEST_PRESSURE", f)
    _add(res, "TEST_PRESSURE", "warning", f"Presión de prueba {tp / 1e5:.2f} bar = {ratio:.2f} × diseño "
                                          f"(UG-99: ≈ 1,3 × P corregida por temperatura)", f, ratio=ratio)


def _shell_geom(m: EquipmentModel) -> tuple[float | None, float | None]:
    od = PH.outside_diameter(m)
    tl = mm(m.shell.tangent_length) or (sum(mm(s.length) or 0 for s in m.shell.sections) or None)
    return od, tl


@_check
def nozzle_envelope(m: EquipmentModel, res: ValidationResult) -> None:
    if not PH.is_vertical(m) and m.etype not in (EquipmentType.HORIZONTAL_VESSEL, EquipmentType.HEAT_EXCHANGER):
        return _skip(res, "NOZZLE_ENVELOPE")
    od, tl = _shell_geom(m)
    if od is None or tl is None:
        return _skip(res, "NOZZLE_ENVELOPE")
    pref = m.conventions.projection_reference.value or S.ProjectionReference.AXIS
    any_checked = False
    for n in m.nozzles:
        if (n.location.value or NozzleLocation.SHELL) != NozzleLocation.SHELL:
            continue
        e = PH.nozzle_absolute_elevation(m, n)
        p = mm(n.projection)
        f = [f"nozzles[{n.key}].elevation", f"nozzles[{n.key}].projection"]
        if e is not None:
            any_checked = True
            if e < -1 or e > tl + 1:
                _add(res, "NOZZLE_ENVELOPE", "error", f"{n.key}: a {e:.0f} mm de la TL inferior, fuera de la "
                                                      f"envolvente (TL-TL {tl:.0f} mm)", f[:1], station=e)
                continue
        if p is not None and pref == S.ProjectionReference.AXIS:
            any_checked = True
            if p <= od / 2:
                _add(res, "NOZZLE_ENVELOPE", "error", f"{n.key}: la cara de brida ({p:.0f} mm del eje) queda dentro "
                                                      f"del casco (radio {od / 2:.0f} mm)", f[1:], projection=p)
                continue
        _ok(res, "NOZZLE_ENVELOPE", f)
    if not any_checked:
        _skip(res, "NOZZLE_ENVELOPE")


@_check
def nozzle_spacing(m: EquipmentModel, res: ValidationResult) -> None:
    if not PH.is_vertical(m):
        return _skip(res, "NOZZLE_SPACING")
    od, _ = _shell_geom(m)
    if od is None:
        return _skip(res, "NOZZLE_SPACING")
    pref = m.conventions.projection_reference.value or S.ProjectionReference.AXIS
    cw = m.conventions.orientation_clockwise.value is not False
    items = []
    for n in m.nozzles:
        if (n.location.value or NozzleLocation.SHELL) != NozzleLocation.SHELL:
            continue
        e, th = PH.nozzle_absolute_elevation(m, n), n.orientation.si_value
        nps = n.size.value
        if e is None or th is None or nps is None:
            continue
        try:
            neck = PIPE.pipe_od(nps)
            fl = FL.flange(nps, int(n.rating.value or 150)).od
        except KeyError:
            continue
        p = mm(n.projection)
        face_r = (p if pref == S.ProjectionReference.AXIS else od / 2 + p) if p is not None else od / 2 + 200
        az = math.radians(th if cw else -th)
        items.append((n.key, e, az, neck, fl, face_r))
    if len(items) < 2:
        return _skip(res, "NOZZLE_SPACING")
    R = od / 2
    bad = False
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            dz = b[1] - a[1]
            dang = abs((b[2] - a[2] + math.pi) % (2 * math.pi) - math.pi)
            arc = R * dang
            gap = math.hypot(dz, arc) - (a[3] + b[3]) / 2
            if gap < 50.0:
                bad = True
                _add(res, "NOZZLE_SPACING", "error" if gap < 0 else "warning",
                     f"{a[0]} y {b[0]}: cuellos a {gap:.0f} mm (mínimo recomendado 50 mm entre soldaduras)",
                     [f"nozzles[{a[0]}].elevation", f"nozzles[{b[0]}].elevation"], gap=gap)
                continue
            # choque de bridas: discos en sus caras
            pa = np.array([a[5] * math.sin(a[2]), a[5] * math.cos(a[2]), a[1]])
            pb = np.array([b[5] * math.sin(b[2]), b[5] * math.cos(b[2]), b[1]])
            if np.linalg.norm(pa - pb) < (a[4] + b[4]) / 2:
                bad = True
                _add(res, "NOZZLE_SPACING", "error", f"{a[0]} y {b[0]}: las bridas se solapan",
                     [f"nozzles[{a[0]}].orientation", f"nozzles[{b[0]}].orientation"])
    if not bad:
        _ok(res, "NOZZLE_SPACING", [f"nozzles[{k[0]}].elevation" for k in items])


@_check
def standard_series(m: EquipmentModel, res: ValidationResult) -> None:
    for n in m.nozzles:
        f = [f"nozzles[{n.key}].size", f"nozzles[{n.key}].rating"]
        sz, rt = n.size.value, n.rating.value
        problems = []
        if sz is not None and (n.size.unit or "in") == "in" and not PIPE.is_standard_nps(sz):
            problems.append(f'tamaño {sz:g}" no estándar')
        if sz is not None and (n.size.unit or "") == "mm":
            try:
                PIPE.dn_to_nps(int(sz))
            except KeyError:
                problems.append(f"DN{sz:g} no estándar")
        if rt is not None and (n.rating_system.value or "ASME").upper() == "ASME" and not FL.is_standard_rating(rt):
            problems.append(f"clase {rt} no estándar")
        if problems:
            _add(res, "STANDARD_SERIES", "warning", f"{n.key}: " + "; ".join(problems), f)
        elif sz is not None or rt is not None:
            _ok(res, "STANDARD_SERIES", f)


@_check
def flange_rating(m: EquipmentModel, res: ValidationResult) -> None:
    p = m.design.design_pressure.si_value
    t = m.design.design_temperature.si_value
    if p is None:
        return _skip(res, "FLANGE_RATING")
    t = 38.0 if t is None else t
    pbar = p / 1e5
    mat = m.design.material_nozzles.value or m.design.material_shell.value
    for n in m.nozzles:
        rt = n.rating.value
        if rt is None or not FL.is_standard_rating(rt):
            continue
        cap = FL.flange_rating(rt, t, mat)
        f = [f"nozzles[{n.key}].rating", "design.design_pressure", "design.design_temperature"]
        if pbar <= cap + 1e-6:
            _ok(res, "FLANGE_RATING", f)
        else:
            need = FL.min_class_for(pbar, t, mat)
            _add(res, "FLANGE_RATING", "error", f"{n.key}: clase {rt} admite {cap:.1f} bar a {t:.0f} °C, menos que la "
                                                f"presión de diseño {pbar:.1f} bar (mínimo clase {need})", f,
                 capacity_bar=cap, design_bar=pbar)


@_check
def slenderness(m: EquipmentModel, res: ValidationResult) -> None:
    od, tl = _shell_geom(m)
    if od is None or tl is None or not _is_vessel(m):
        return _skip(res, "SLENDERNESS")
    rng = {EquipmentType.COLUMN: (3, 60), EquipmentType.STORAGE_TANK: (0.15, 3),
           EquipmentType.HORIZONTAL_VESSEL: (1.2, 10), EquipmentType.HEAT_EXCHANGER: (2, 20)}.get(m.etype, (0.8, 12))
    r = tl / od
    f = ["shell.tangent_length", "shell.inside_diameter"]
    if rng[0] <= r <= rng[1]:
        return _ok(res, "SLENDERNESS", f)
    _add(res, "SLENDERNESS", "warning", f"Relación L/D = {r:.2f} fuera del rango habitual {rng} para "
                                        f"{m.etype.value}", f, ratio=r)


@_check
def positive(m: EquipmentModel, res: ValidationResult) -> None:
    bad = []
    # Un fondo plano (o sin fondo) tiene profundidad 0 de verdad: el fondo de un tanque apoyado no es un error.
    zero_ok = {f"{side}.depth" for side in ("bottom_head", "top_head")
               if getattr(getattr(m, side, None), "type", None) is not None
               and getattr(m, side).type.value in (S.HeadType.FLAT, S.HeadType.NONE)}
    for p, f in S.flatten(m).items():
        if p in zero_ok and f.si_value == 0:
            continue
        if isinstance(f, S.Length) and f.si_value is not None and f.si_value <= 0 and not p.endswith(
                ("elevation", "orientation", "position_x", "position_y", "datum_elevation", "radial_offset", "x", "y",
                 "corrosion_allowance", "positions[0]")):
            bad.append(p)
    t, d = mm(m.shell.thickness), PH.inside_diameter(m)
    if t is not None and d is not None and t > d / 4:
        bad.append("shell.thickness")
    if bad:
        _add(res, "POSITIVE", "error", "Dimensiones no positivas o incoherentes: " + ", ".join(bad[:6]), bad)
    else:
        _ok(res, "POSITIVE", [])


def validate_model(m: EquipmentModel) -> ValidationResult:
    res = ValidationResult(tag=m.tag_value)
    for chk in _CHECKS:
        try:
            chk(m, res)
        except Exception as exc:  # un validador nunca rompe el pipeline
            _add(res, chk.__name__.upper(), "info", f"no evaluado: {exc!r}", [])
    return res


def apply_confidence(m: EquipmentModel, res: ValidationResult | None = None) -> EquipmentModel:
    """Devuelve una copia con la confianza ajustada y las señales registradas."""
    res = res or validate_model(m)
    out = m.model_copy(deep=True)
    flat = S.flatten(out)
    for code, fields in res.passed.items():
        for p in fields:
            if p in flat and flat[p].value is not None:
                flat[p].signals[f"val:{code}"] = 1.0
                flat[p].confidence = min(1.0, flat[p].confidence + PASS_BONUS)
    for fnd in res.findings:
        for p in fnd.fields:
            if p in flat and flat[p].value is not None:
                flat[p].signals[f"val:{fnd.code}"] = -1.0 if fnd.severity == "error" else -0.5
                flat[p].confidence = max(0.0, flat[p].confidence * SEVERITY_FACTOR[fnd.severity])
                if flat[p].reason is None:
                    flat[p].reason = fnd.message
    return out

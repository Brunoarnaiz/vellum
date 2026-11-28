"""Unidades y números tal como aparecen en planos de equipos.

Todo valor del esquema canónico guarda tres cosas: el valor leído, la unidad
leída y el valor en SI. Aquí vive la conversión, el análisis de números con
formatos distintos (``1500``, ``1.500``, ``1,500``, ``1.5 m``) y la conversión
de SI a las unidades de presentación de ingeniería (mm, kg, bar, °C, °).

Convenciones SI usadas en ``si_value``:

* longitud: m          * masa: kg            * presión: Pa (manométrica si la
* ángulo: grados (°)   * temperatura: °C       unidad leída es manométrica)
* volumen: m³          * densidad: kg/m³     * tensión/esfuerzo: Pa

Nota: ángulo y temperatura no se guardan en rad/K porque nadie los lee así en
un plano y la conversión es exacta (lineal); el diff y los validadores los usan
tal cual.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

# dimensión -> (unidad SI, unidad de presentación, factor SI->presentación)
DIMENSIONS: dict[str, tuple[str, str, float]] = {
    "length": ("m", "mm", 1000.0),
    "mass": ("kg", "kg", 1.0),
    "pressure": ("Pa", "bar", 1e-5),
    "temperature": ("degC", "°C", 1.0),
    "angle": ("deg", "°", 1.0),
    "volume": ("m3", "m³", 1.0),
    "density": ("kg/m3", "kg/m³", 1.0),
    "stress": ("Pa", "MPa", 1e-6),
    "area": ("m2", "m²", 1.0),
    "dimensionless": ("1", "", 1.0),
}


@dataclass(frozen=True)
class UnitDef:
    dimension: str
    factor: float  # multiplica al valor leído para obtener SI
    offset: float = 0.0  # se suma tras multiplicar (temperatura)
    gauge: bool | None = None  # presión manométrica (True), absoluta (False), sin indicar (None)


_U: dict[str, UnitDef] = {}


def _reg(names: str, ud: UnitDef) -> None:
    for n in names.split("|"):
        _U[n] = ud


# longitud
_reg("mm|millimetre|millimeter|milímetros|milimetros", UnitDef("length", 1e-3))
_reg("cm", UnitDef("length", 1e-2))
_reg("m|metre|meter|metros", UnitDef("length", 1.0))
_reg('in|inch|"|”|pulg|inches', UnitDef("length", 0.0254))
_reg("ft|'|feet|foot", UnitDef("length", 0.3048))
# masa
_reg("kg|kgs|kilogram|kilogramos", UnitDef("mass", 1.0))
_reg("t|ton|tonne|tm|te", UnitDef("mass", 1000.0))
_reg("lb|lbs", UnitDef("mass", 0.45359237))
# presión
_reg("pa", UnitDef("pressure", 1.0))
_reg("kpa", UnitDef("pressure", 1e3))
_reg("mpa", UnitDef("pressure", 1e6))
_reg("kpag", UnitDef("pressure", 1e3, gauge=True))
_reg("mpag", UnitDef("pressure", 1e6, gauge=True))
_reg("bar", UnitDef("pressure", 1e5))
_reg("barg|bar(g)|bar g|bar.g", UnitDef("pressure", 1e5, gauge=True))
_reg("bara|bar(a)|bar a", UnitDef("pressure", 1e5, gauge=False))
_reg("kg/cm2|kg/cm²|kgf/cm2|kgf/cm²", UnitDef("pressure", 98066.5))
_reg("kg/cm2g|kg/cm²g|kg/cm2(g)|kgf/cm2g", UnitDef("pressure", 98066.5, gauge=True))
_reg("psi", UnitDef("pressure", 6894.757))
_reg("psig", UnitDef("pressure", 6894.757, gauge=True))
_reg("psia", UnitDef("pressure", 6894.757, gauge=False))
_reg("mbar", UnitDef("pressure", 100.0))
_reg("mmh2o|mm h2o|mmwc|mm wc", UnitDef("pressure", 9.80665))
# temperatura
_reg("°c|ºc|degc|c|celsius|° c|º c", UnitDef("temperature", 1.0))
_reg("°f|ºf|degf|f", UnitDef("temperature", 5 / 9, offset=-32 * 5 / 9))
_reg("k|kelvin", UnitDef("temperature", 1.0, offset=-273.15))
# ángulo
_reg("°|º|deg|degree|degrees|grados", UnitDef("angle", 1.0))
_reg("rad", UnitDef("angle", 180 / math.pi))
# volumen
_reg("m3|m³|m^3", UnitDef("volume", 1.0))
_reg("l|litre|liter|litros|lt", UnitDef("volume", 1e-3))
_reg("gal|usgal", UnitDef("volume", 0.003785411784))
_reg("bbl", UnitDef("volume", 0.158987294928))
# densidad
_reg("kg/m3|kg/m³", UnitDef("density", 1.0))
_reg("g/cm3|g/cm³|kg/l", UnitDef("density", 1000.0))
# área
_reg("m2|m²", UnitDef("area", 1.0))
_reg("mm2|mm²", UnitDef("area", 1e-6))
# adimensional
_reg("%", UnitDef("dimensionless", 0.01))
_reg("|-|1", UnitDef("dimensionless", 1.0))


def normalize_unit(unit: str | None) -> str:
    if unit is None:
        return ""
    u = unit.strip().lower().replace(" ", " ")
    u = re.sub(r"\s+", " ", u)
    return u


def unit_def(unit: str | None) -> UnitDef | None:
    u = normalize_unit(unit)
    if u in _U:
        return _U[u]
    u2 = u.replace(" ", "")
    return _U.get(u2)


def dimension_of(unit: str | None) -> str | None:
    ud = unit_def(unit)
    return ud.dimension if ud else None


def to_si(value: float, unit: str | None) -> float:
    ud = unit_def(unit)
    if ud is None:
        raise ValueError(f"unidad desconocida: {unit!r}")
    return value * ud.factor + ud.offset


def from_si(si_value: float, unit: str) -> float:
    ud = unit_def(unit)
    if ud is None:
        raise ValueError(f"unidad desconocida: {unit!r}")
    return (si_value - ud.offset) / ud.factor


def si_to_display(si_value: float, dimension: str) -> tuple[float, str]:
    """SI -> unidad de presentación de ingeniería (mm, kg, bar, °C, °...)."""
    _, disp, f = DIMENSIONS[dimension]
    return si_value * f, disp


def display_to_si(value: float, dimension: str) -> float:
    _, _, f = DIMENSIONS[dimension]
    return value / f


def is_gauge(unit: str | None) -> bool | None:
    ud = unit_def(unit)
    return ud.gauge if ud else None


# --------------------------------------------------------------------------
# Números
# --------------------------------------------------------------------------
_NUM_RE = re.compile(
    r"""(?P<sign>[-+−–]?)\s*(?P<num>(?:\d{1,3}(?:[.,\s '’]\d{3}(?!\d))+|\d+)(?:[.,]\d+)?|[.,]\d+)"""
)
_FRACTION_RE = re.compile(r"^(?:(?P<whole>\d+)[\s-]+)?(?P<n>\d+)/(?P<d>\d+)$")


def parse_number(text: str, prefer: str = "thousands") -> float:
    """Analiza un número escrito en un plano.

    * ``1500``, ``1 500``, ``1'500`` -> 1500
    * ``1.500`` / ``1,500`` (separador y exactamente tres cifras) -> ambiguo;
      ``prefer="thousands"`` (por defecto, cotas en mm) da 1500 y
      ``prefer="decimal"`` da 1.5.
    * ``1.500,5`` y ``1,500.5`` -> 1500.5 (el último separador es el decimal)
    * ``1,5`` / ``1.5`` -> 1.5
    * ``1 1/2`` / ``3/4`` -> fracciones (tamaños en pulgadas)
    """
    s = text.strip().replace("−", "-").replace("–", "-")
    m = _FRACTION_RE.match(s)
    if m:
        whole = float(m.group("whole") or 0)
        return whole + float(m.group("n")) / float(m.group("d"))
    m = _NUM_RE.search(s)
    if not m:
        raise ValueError(f"no hay número en {text!r}")
    sign = -1.0 if m.group("sign") in ("-", "−", "–") else 1.0
    num = m.group("num")
    num = re.sub(r"[\s '’]", "", num)
    has_dot, has_comma = "." in num, "," in num
    if has_dot and has_comma:
        dec = "." if num.rfind(".") > num.rfind(",") else ","
        thou = "," if dec == "." else "."
        num = num.replace(thou, "").replace(dec, ".")
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        parts = num.split(sep)
        if len(parts) > 2:  # 1.500.000
            num = "".join(parts)
        elif len(parts[1]) == 3 and parts[0] not in ("", "0") and prefer == "thousands":
            num = "".join(parts)
        else:
            num = parts[0] + "." + parts[1]
    return sign * float(num)


_PREFIX_RE = re.compile(r"^\s*(?:[Øø⌀]|DN|NPS|R|H|L|EL\.?|=|~|≈|\+/-)?\s*", re.IGNORECASE)
_FRAC_PREFIX_RE = re.compile(r"^(?P<num>(?:\d+[\s-]+)?\d+/\d+)(?P<rest>.*)$")


@dataclass
class ParsedQuantity:
    value: float
    unit: str | None
    si_value: float | None
    dimension: str | None


def parse_quantity(text: str, default_unit: str | None = None, prefer: str = "thousands") -> ParsedQuantity:
    """``"1500 mm"`` -> (1500, mm, 1.5 m). ``"Ø1.5 m"`` -> (1.5, m, 1.5). ``'6"'`` -> (6, in).

    Si no hay unidad explícita se usa ``default_unit`` (la del plano).
    """
    s = _PREFIX_RE.sub("", text.strip(), count=1)
    m = _FRAC_PREFIX_RE.match(s)
    if m:
        value = parse_number(m.group("num"))
        rest = m.group("rest")
    else:
        m2 = _NUM_RE.search(s)
        if not m2:
            raise ValueError(f"no hay número en {text!r}")
        value = parse_number(m2.group(0), prefer=prefer)
        rest = s[m2.end():]
    unit_txt = rest.strip().rstrip(".").strip()
    if unit_txt:
        if unit_def(unit_txt) is None:
            raise ValueError(f"unidad desconocida en {text!r}: {unit_txt!r}")
        unit: str | None = unit_txt
    else:
        unit = default_unit
    if unit is None:
        return ParsedQuantity(value, None, None, None)
    return ParsedQuantity(value, unit, to_si(value, unit), dimension_of(unit))


def format_number(value: float, style: str = "plain", decimals: int = 0) -> str:
    """Formatos alternativos de un mismo número (ruido realista del generador).

    style: plain ``1500``, es ``1.500``, en ``1,500``, space ``1 500``.
    """
    q = round(value, decimals)
    if decimals == 0:
        q = int(round(q))
    if style == "plain":
        return f"{q:.{decimals}f}" if decimals else str(q)
    raw = f"{q:,.{decimals}f}"
    if style == "en":
        return raw
    if style == "es":
        return raw.replace(",", "X").replace(".", ",").replace("X", ".")
    if style == "space":
        return raw.replace(",", " ")
    raise ValueError(style)

"""Punto de entrada de la geometría: elige la familia del equipo, la construye y la lleva al origen pedido.

El origen por defecto es el datum de elevaciones del plano (``origin="datum"``): así la Z de una cara de brida en el
IFC es exactamente la elevación escrita en el plano. También ``origin="base"`` (cara inferior del soporte en z = 0)
o ``origin="btl"``. Todo valor que falta se sustituye por uno por defecto razonable y queda registrado como
``Assumption`` (se marca «inferido» en el IFC).

Viene de hack-tc03: ``build_assembly`` de ``ga2model/geometry/families.py``.
"""
from __future__ import annotations

import numpy as np

from vellum.core.contrato.esquema import ElevationDatum, EquipmentModel, EquipmentType, mm

from .horizontales import _horizontal, _horizontal_nozzles
from .maquinas import _generic_box, _machine
from .piezas import Assembly, _Ctx
from .primitivas import translate
from .verticales import _vertical, _vertical_nozzles


def build_assembly(model: EquipmentModel, origin: str = "datum", *, ifc_template: str | None = None) -> Assembly:
    """Construye la geometría del equipo. ``origin``: ``datum`` | ``base`` | ``btl``."""
    ctx = _Ctx(model)
    et = model.etype
    tpl = (ifc_template or "").strip().lower() or None
    datum = model.conventions.elevation_datum.value or ElevationDatum.BTL
    dat_el = mm(model.conventions.datum_elevation) or 0.0
    is_other_package = (
        et == EquipmentType.OTHER
        and model.package is not None
        and model.shell.inside_diameter.value is None
        and model.shell.outside_diameter.value is None
    )
    is_generic_fallback = (
        tpl == "generic_box"
        or (
            et == EquipmentType.OTHER
            and model.package is None
            and model.shell.inside_diameter.value is None
            and model.shell.outside_diameter.value is None
            and model.shell.tangent_length.value is None
        )
    )
    if is_generic_fallback:
        comps, base_z, geo = _generic_box(model, ctx)
        btl_to_datum = dat_el if datum == ElevationDatum.GRADE else 0.0
    elif tpl == "rotating" or et in (EquipmentType.PUMP, EquipmentType.COMPRESSOR) or is_other_package:
        comps, base_z, geo = _machine(model, ctx)
        offset = dat_el if datum == ElevationDatum.GRADE else 0.0  # máquinas: datum = base
        btl_to_datum = offset
    elif et in (EquipmentType.HORIZONTAL_VESSEL, EquipmentType.HEAT_EXCHANGER):
        comps, base_z, geo = _horizontal(model, ctx)
        # z = 0 en el eje; elevaciones del plano en horizontales son estaciones a lo largo del eje
        if datum == ElevationDatum.AXIS:
            btl_to_datum = 0.0
        elif datum == ElevationDatum.GRADE:
            btl_to_datum = -base_z + dat_el
        else:
            btl_to_datum = -base_z
        comps += _horizontal_nozzles(model, ctx, geo)
    else:
        comps, base_z, geo = _vertical(model, ctx)
        if datum == ElevationDatum.BTL:
            btl_to_datum = 0.0
        elif datum == ElevationDatum.GRADE:
            btl_to_datum = -base_z + dat_el
        else:  # BASE (y AXIS sin sentido en verticales)
            btl_to_datum = -base_z
        comps += _vertical_nozzles(model, ctx, geo, btl_to_datum)
    # sistema de salida
    if origin == "datum":
        shift = btl_to_datum
    elif origin == "base":
        shift = -base_z
    elif origin == "btl":
        shift = 0.0
    else:
        raise ValueError(origin)
    T = translate(0, 0, shift)
    for c in comps:
        for s in c.solids:
            s.placement = T @ s.placement
        if c.port is not None:
            c.port.position = c.port.position + np.array([0.0, 0.0, shift])
    return Assembly(model, comps, origin, btl_to_datum, ctx.assumptions, ctx.warnings)

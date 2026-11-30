"""Tablas de normas transcritas para modelar y validar, no para calcular. Las usan la fase 03 (inferir), la 04
(modelar) y la 05 (validar).

    tuberia     diámetro exterior y espesores (ASME B36.10M / B36.19M), equivalencia NPS ↔ DN
    bridas      bridas ASME B16.5 (welding neck) y tabla presión–temperatura
    materiales  tensión admisible (ASME II-D, aproximada) y densidad
    fondos      perfiles de fondos por revolución (2:1, F&D, Klöpper…): profundidad, volumen y perfil exterior

Viene de hack-tc03: ``ga2model/standards/`` y ``ga2model/geometry/heads.py`` (los fondos van aquí porque los usan
la física compartida, la inferencia y los validadores, no solo el motor IFC).
"""
from .tuberia import NPS_SERIES, dn_to_nps, nps_to_dn, pipe_od, wall_thickness  # noqa: F401
from .bridas import CLASSES, flange, flange_rating  # noqa: F401

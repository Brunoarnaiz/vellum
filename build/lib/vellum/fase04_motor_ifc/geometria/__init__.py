"""Modelo paramétrico: JSON definitivo → componentes con sólidos, puertos y supuestos.

Viene de hack-tc03: ``ga2model/geometry/`` (``families.py`` partido por familia y ``primitives.py``). Los perfiles
de fondos (``heads.py``) están en ``vellum.core.normas.fondos``, porque también los usan la inferencia y la física.

    primitivas    sólidos con colocación (revolución, cilindro, extrusión), convertibles a malla y a IFC
    piezas        Assumption, Port, Component, Assembly y el contexto de valores por defecto
    boquillas     cuello + cubo + brida, tamaño y clase resueltos, flujo y equipo conectado
    verticales    recipiente vertical, columna y tanque (faldón, patas, fondo plano)
    horizontales  recipiente horizontal e intercambiador (silletas)
    maquinas      bomba y compresor, y la caja genérica de reserva
    ensamblaje    build_assembly: elige la familia y lleva el equipo al origen pedido

La usan el escritor IFC de esta fase y, por inyección (sin importar de aquí), el inspector G10 de la fase 05.
"""

from .boquillas import nozzle_solids  # noqa: F401
from .ensamblaje import build_assembly  # noqa: F401
from .piezas import COLORS, Assembly, Assumption, Component, Port  # noqa: F401
from .primitivas import (  # noqa: F401
    SECTIONS, Cylinder, Extrusion, Revolved, Solid, box, frame, frustum, merge, translate,
)

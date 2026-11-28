"""Abrir un IFC (ruta o fichero ya abierto). Es el ``open_ifc`` de hack-tc03 (``ga2model/ifc/reader.py``): la fase 05
tiene el suyo en ``lectura.py``, pero una fase no importa de otra y aquí basta con esto.
"""
from __future__ import annotations

from pathlib import Path

import ifcopenshell


def open_ifc(source: str | Path | ifcopenshell.file) -> ifcopenshell.file:
    if isinstance(source, ifcopenshell.file):
        return source
    return ifcopenshell.open(str(source))

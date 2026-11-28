"""Publicación: solo se publica el IFC que pasa G08, G09 y G10, y G11 o no tiene referencia comparable, y solo el de
la versión vigente del JSON.

Viene de hack-tc03: ``ga2model/ifc/publication.py`` y las vistas de publicación de la migración 0404.
"""

from .publicar import (  # noqa: F401
    G11_PUBLICABLES, artefacto_vigente, motivo_no_publicable, publicar, version_vigente,
)

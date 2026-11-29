"""Las fases sobre ficheros, sin almacén: ``python -m vellum ficheros …``.

Compone fases (por eso vive en el orquestador): la tubería IFC entera sobre un JSON en disco (``tuberia``) y los
comandos de ``ga2model/cli.py`` de hack-tc03 que trabajan con JSON e IFC locales (``cli``).

    from vellum.core.orquestador.ficheros import compilar_ficheros
    compilar_ficheros("EJ-V-0001_rev1.modelo.json", "out/EJ-V-0001")   # IFC, G08–G11 y resumen.json
"""
from vellum.core.orquestador.ficheros.tuberia import Paquete, compilar_ficheros  # noqa: F401

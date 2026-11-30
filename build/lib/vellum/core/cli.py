"""CLI de vellum (``python -m vellum …``). Reúne las de hack-tc03: ``ga2model/cli.py``, ``ingest/cli.py`` y
``extract/cli.py``. Cada fase cuelga su grupo de subcomandos aquí a medida que se migra:

    python -m vellum ingesta …     fase 01 (vellum.fase01_ingesta.cli)
    python -m vellum extraccion …  fase 02 (vellum.fase02_extraccion.cli)
    python -m vellum inferencia …  fase 03 (vellum.fase03_inferencia.cli)
    python -m vellum ifc …         fases 04–06 encadenadas hasta ifc_models (vellum.core.orquestador.ifc.cli)
    python -m vellum revision …    fase 06: diff entre revisiones (vellum.fase06_revision.cli)
    python -m vellum datum …       fase 06: Datum, el asistente (vellum.fase06_revision.datum.cli)
    python -m vellum worker …      el worker: cola ops.jobs y fases 01 → 06 encadenadas (vellum.core.orquestador.worker.cli)
    python -m vellum ficheros …    JSON e IFC en disco, sin almacén (vellum.core.orquestador.ficheros.cli)
"""

from __future__ import annotations

import argparse
import importlib
import sys

GRUPOS = {
    "ingesta": ("vellum.fase01_ingesta.cli", "fase 01: subida, registro, preprocesado y clasificación de documentos"),
    "extraccion": ("vellum.fase02_extraccion.cli", "fase 02: extractor determinista → JSON crudo (capa A)"),
    "inferencia": ("vellum.fase03_inferencia.cli", "fase 03: JSON crudo → JSON definitivo (capa B) y preguntas"),
    "ifc": ("vellum.core.orquestador.ifc.cli", "fases 04–06: JSON definitivo → IFC validado y publicado (ifc_models)"),
    "revision": ("vellum.fase06_revision.cli", "fase 06: diff entre revisiones, IFC↔IFC y resumen de impacto"),
    "datum": ("vellum.fase06_revision.datum.cli", "fase 06: Datum, el asistente (catálogo y preguntas)"),
    "worker": ("vellum.core.orquestador.worker.cli",
               "el worker: cola ops.jobs y todas las fases encadenadas, del PDF subido a ifc_models"),
    "ficheros": ("vellum.core.orquestador.ficheros.cli",
                 "JSON e IFC en disco, sin almacén: muestras, IFC, G08–G11, faults, esquemas e inferencia"),
}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] in GRUPOS:
        return importlib.import_module(GRUPOS[argv[0]][0]).main(argv[1:])
    parser = argparse.ArgumentParser(
        prog="vellum", description="Planos GA en PDF → IFC4 trazable.",
        epilog="grupos:\n" + "\n".join(f"  {k:10} {d}" for k, (_, d) in GRUPOS.items())
               + "\n\nAyuda de cada grupo: python -m vellum <grupo> --help",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("grupo", nargs="?", choices=list(GRUPOS))
    parser.parse_args(argv)
    parser.print_help()
    return 0

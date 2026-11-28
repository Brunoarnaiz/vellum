"""CLI de vellum (``python -m vellum``). Reúne las de hack-tc03: ``ga2model/cli.py``, ``ingest/cli.py`` y
``extract/cli.py``. Los subcomandos llegan con la migración del código.
"""

import argparse


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vellum", description="Planos GA en PDF → IFC4 trazable.")
    parser.parse_args(argv)
    parser.print_help()
    return 0

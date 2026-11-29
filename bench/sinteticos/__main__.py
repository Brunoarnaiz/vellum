"""Genera los planos sintéticos y su verdad.

    python -m bench.sinteticos generar --out out/sinteticos          # todos los equipos y revisiones
    python -m bench.sinteticos generar --out out/sinteticos --tag SYN-C-1101

Estructura de salida (la misma que el dataset del reto, para que la ingesta la reconozca):

    <out>/Vessels/<TAG>/GAD_<TAG>_rev<N>.pdf
    <out>/Vessels/<TAG>/<TAG>.ifc                 IFC de referencia (última revisión), para G11
    <out>/verdad/<TAG>_rev<N>.json                verdad para `vellum extraccion evaluate --truth`
    <out>/verdad/<TAG>_rev<N>.modelo.json         EquipmentModel completo, con la caja de cada dato
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import verdad
from .comprobar import problemas
from .equipos import catalogo


def _generar(out: Path, tags: set[str] | None, con_trampas: bool = True) -> int:
    fallos = 0
    for tag, revisiones, plantilla, esperados in catalogo(trampas=con_trampas):
        if tags and tag not in tags:
            continue
        for n, e in enumerate(revisiones, 1):
            p = [] if e.trampa else problemas(e)
            if p:
                print(f"{tag} rev{n}: el modelo limpio tiene problemas:\n  " + "\n  ".join(p), file=sys.stderr)
                fallos += 1
                continue
            doc, h = plantilla(e)
            destino = out / "Vessels" / tag / f"GAD_{tag}_rev{n}.pdf"
            destino.parent.mkdir(parents=True, exist_ok=True)
            doc.set_metadata({"title": f"{tag} GENERAL ARRANGEMENT rev {e.rev}", "author": "Vellum bench",
                              "creator": "bench.sinteticos", "producer": "PyMuPDF",
                              "creationDate": f"D:{e.fecha.replace('-', '')}000000Z",
                              "modDate": f"D:{e.fecha.replace('-', '')}000000Z"})
            doc.save(destino, garbage=4, deflate=True, no_new_id=True)
            modelo = verdad.escribir(out, e, n, destino.name, h.palabras)
            if esperados:
                (out / "verdad" / f"{tag}_rev{n}.faults_esperados.json").write_text(
                    json.dumps(esperados, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"{destino}  ({len(h.palabras)} textos, {len(e.boquillas)} boquillas)")
            if n == len(revisiones):
                ref = verdad.ifc_referencia(modelo, out / "Vessels" / tag / f"{tag}.ifc")
                print(f"{ref}  (IFC de referencia desde la verdad)")
    return 1 if fallos else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.sinteticos")
    sub = ap.add_subparsers(dest="orden", required=True)
    g = sub.add_parser("generar", help="genera los PDF")
    g.add_argument("--out", type=Path, required=True)
    g.add_argument("--tag", action="append")
    g.add_argument("--sin-trampas", action="store_true", help="solo los equipos limpios")
    p = sub.add_parser("puntuar", help="compara lo que sacó el pipeline con la verdad")
    p.add_argument("--out", type=Path, required=True, help="carpeta generada (con verdad/)")
    p.add_argument("--almacen", type=Path, required=True, help="carpeta del almacén local del pipeline")
    p.add_argument("--informe", type=Path, help="Markdown de salida (por defecto, a la pantalla)")
    a = ap.parse_args(argv)
    if a.orden == "generar":
        return _generar(a.out, set(a.tag) if a.tag else None, not a.sin_trampas)
    if a.orden == "puntuar":
        from .puntuar import informe, puntuar

        texto = informe(puntuar(a.out, a.almacen))
        if a.informe:
            a.informe.write_text(texto, encoding="utf-8")
            print(f"informe en {a.informe}")
        else:
            print(texto)
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

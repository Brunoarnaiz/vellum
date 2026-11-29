# examples

Muestras sintéticas, sin datos del reto: JSON, IFC, informe IDS, validación y un par de revisiones con su delta y
su BCF.

Los JSON de `samples/` son las muestras de `vellum.core.contrato.muestras`. Sus IFC, informes IDS y validaciones se
generan con `python -m vellum ficheros samples --out out/samples` (no se guardan en git), y el IFC de cambios y el
delta de dos revisiones, con `python -m vellum ficheros compilar B.json --anterior A.json` (ver `docs/ficheros.md`).

Viene de hack-tc03: `examples/`.

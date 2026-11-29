# CLI de ficheros

`python -m vellum ficheros …` trabaja con JSON e IFC en disco, sin almacén ni red: sirve para probar un JSON antes de
cargarlo, ver qué IFC saldría, validar un IFC suelto o medir la capa de inferencia. Código:
`src/vellum/core/orquestador/ficheros/` (vive en el orquestador porque compone fases). Viene de `ga2model/cli.py` de
hack-tc03.

Los JSON pueden ser `EquipmentModel` o el JSON definitivo del contrato (capa B, `ga2model.model/…`), y se cargan igual
que en el tramo IFC del orquestador, con la plantilla que declare el JSON. Nada llama a modelos de pago salvo
`resolve --juez`.

| Comando | Qué hace |
|---|---|
| `samples [--out DIR]` | Las muestras sintéticas (`core/contrato/muestras`): JSON, IFC, informe IDS en HTML y validación |
| `ifc MODELO.json [--out X.ifc] [--schema IFC4X3] [--infer --rules R.yaml …]` | IFC de un JSON, sin validar; con `--infer`, completado antes con la capa de inferencia |
| `ifc-contrato [MODELO.json …] [--out DIR]` | IFC y G08 de cada JSON definitivo → `<out>/<TAG>/rev<N>.ifc` (por defecto, `contracts/ejemplos`) |
| `compilar MODELO.json [--anterior A.json] [--ifc-anterior A.ifc] [--ref REF.ifc] [--out DIR] [--timestamp T] [--json]` | La tubería entera: IFC con faults (fase 04), G08–G11 (fase 05) y, con revisión anterior, IFC de cambios, diff, resumen y BCF (fase 06) |
| `validate X.ifc [--html IDS.html]` | G08 (esquema, unidades, sólidos) y G09 (IDS) |
| `inspect X.ifc MODELO.json` | G10: la geometría del IFC frente al JSON |
| `compare NUESTRO.ifc REFERENCIA.ifc` | G11: frente a un IFC de referencia |
| `faults MODELO.json [--json]` | Informe de faults con los validadores y las reglas de la fase 03 (sale con 1 si hay bloqueantes) |
| `schemas [--out contracts/esquemas]` | JSON Schema de `EquipmentModel`, `FaultReport`, `RevisionDelta` e `InferenceReport` |
| `infer MODELO.json [--rules …] [--notes …] [--prev A.json] [--out X.json] [--report R.json]` | Capa de inferencia sobre un modelo |
| `infer-backtest [--check] [--update] [--baseline F]` | «Ocultar y predecir» sobre las muestras; `--check` es la puerta de regresión contra `bench/inferencia_linea_base.json` |
| `infer-rules` | Catálogo de reglas y plantillas de notas |
| `infer-fit MODELO.json … [--out empresa.yaml]` | Priors de empresa a partir de equipos validados |
| `resolve LECTURAS.json [--out X.json] [--rows DIR] [--as-of T] [--juez]` | JSON crudo (capa A) → JSON definitivo (capa B), y las filas de `validated_extractions` y `extracted_fields` |

El diff entre revisiones (`diff`, `ifcdiff`, `summary`) sigue en `python -m vellum revision`.

## `compilar`

Es lo que hace el tramo IFC con una orden (`core/orquestador/ifc/proceso.py`), pero sobre ficheros. Deja en la
carpeta de salida (`out/compilar/<nombre>` por defecto):

```
ifc/<TAG>_rev<N>/<artifact_id>/model.ifc        el IFC, con los faults y el delta escritos
ifc/<TAG>_rev<N>/<artifact_id>/model_diff.ifc   con --anterior: el IFC de cambios
validacion.md                                   G08–G11, inspección G10 y faults
delta/                                          con --anterior: revision_diff.json, executive_summary.json, diff_ifc.json, changes.bcf
resumen.json                                    artifact_id, estado (VALIDATED · DRAFT · REJECTED), controles y rutas
```

Con el mismo `--timestamp` el IFC sale igual byte a byte. Sale con 0 si G08 y G10 pasan. Frente al tramo del
almacén: no enriquece el modelo con `equipment` ni con `processing_profiles` (no los hay) y la revisión anterior es la
que se pasa.

```bash
python -m vellum ficheros compilar contracts/ejemplos/EJ-V-0001_rev1.modelo.json
python -m vellum ficheros compilar rev2.modelo.json --anterior rev1.modelo.json --ref referencia.ifc --out out/v2
```

## Diferencias con hack-tc03

- `bundle` es `compilar`, y ya no deja filas de `gold.*`: el tramo IFC del orquestador es quien guarda.
- `bank` (banco sintético de revisiones) no está.
- `diff`, `ifcdiff` y `summary` están en `python -m vellum revision`.
- La línea base del backtest está en `bench/inferencia_linea_base.json` (antes `scores/inference_baseline.json`), con
  los mismos números; `tests/core/test_ficheros.py` la comprueba en cada ejecución de los tests.
- Los JSON Schema van a `contracts/esquemas/` y un test comprueba que están al día.

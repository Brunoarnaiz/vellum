# CLI de ficheros

`python -m vellum ficheros …` trabaja con JSON e IFC en disco, sin almacén ni red.

Sirve para probar un JSON antes de cargarlo, ver qué IFC saldría, validar un IFC suelto o medir la capa de
inferencia. Código: `src/vellum/core/orquestador/ficheros/` (vive en el [orquestador](orquestador.md) porque compone
fases).

Los JSON pueden ser `EquipmentModel` o el JSON definitivo del contrato (capa B, `ga2model.model/…`), y se cargan igual
que en el tramo IFC, con la plantilla que declare el JSON. Nada llama a modelos salvo `resolve --juez`
([modelos](modelos.md)).

## Comandos

`--schema` es `IFC4` (por defecto) o `IFC4X3`.

| Comando | Qué hace | Sale con 1 si… |
|---|---|---|
| `samples [--out DIR]` | Las 5 muestras sintéticas (`core/contrato/muestras`): JSON, IFC, informe IDS en HTML y validación, en `out/samples` por defecto | algún IFC no es válido |
| `ifc MODELO.json [--out X.ifc] [--schema S] [--origin O] [--geometry G] [--infer] [--rules R.yaml …]` | IFC de un JSON, sin validar (por defecto, el JSON con extensión `.ifc`). Con `--infer`, completado antes con la capa de inferencia | — |
| `ifc-contrato [MODELO.json …] [--out DIR] [--schema S]` | IFC y G08 de cada JSON definitivo → `<out>/<TAG>/rev<N>.ifc`. Sin ficheros, `contracts/ejemplos/*.modelo.json`; `--out` por defecto, `out/contrato` | algún modelo falla o no pasa G08 |
| `compilar MODELO.json [--anterior A.json] [--ifc-anterior A.ifc] [--ref REF.ifc] [--out DIR] [--schema S] [--timestamp T] [--sin-ids] [--json]` | La tubería entera: IFC con faults (fase 04), G08–G11 (fase 05) y, con revisión anterior, IFC de cambios, diff, resumen y BCF (fase 06) | G08 o G10 no pasan |
| `validate X.ifc [--html IDS.html]` | G08 (esquema, unidades, sólidos) y G09 (IDS) | no pasa |
| `inspect X.ifc MODELO.json [--origin O] [--json]` | G10: la geometría del IFC frente al JSON | no pasa |
| `compare NUESTRO.ifc REFERENCIA.ifc` | G11: frente a un IFC de referencia. Solo informa | — |
| `faults MODELO.json [--json]` | Informe de faults con los validadores y las reglas de la fase 03 | hay bloqueantes |
| `schemas [--out DIR]` | JSON Schema de `EquipmentModel`, `FaultReport`, `RevisionDelta` e `InferenceReport`, en `contracts/esquemas` por defecto | — |
| `infer MODELO.json [--rules …] [--notes …] [--notes-scope S] [--prev A.json] [--out X.json] [--report R.json] [--json]` | Capa de inferencia sobre un modelo | — |
| `infer-backtest [--check] [--update] [--baseline F]` | «Ocultar y predecir» sobre las muestras. `--check` es la puerta de regresión contra `bench/inferencia_linea_base.json`; `--update` la reescribe | con `--check`, empeora |
| `infer-rules` | Catálogo de reglas y plantillas de notas | — |
| `infer-fit MODELO.json … [--out empresa.yaml]` | Priors de empresa a partir de equipos validados (al menos 3 con peso en vacío) | no hay bastantes |
| `resolve LECTURAS.json [--out X.json] [--rows DIR] [--notes …] [--as-of T] [--juez] [--juez-modelo opus\|sonnet\|haiku]` | JSON crudo (capa A) → JSON definitivo (capa B), y las filas de `validated_extractions` y `extracted_fields` | el JSON no cumple el contrato |

`resolve --juez` revisa los casos dudosos con el juez LLM de la fase 03 y gasta en modelos (Opus por defecto, o
`VELLUM_JUEZ_MODELO`; necesita `ANTHROPIC_API_KEY` o `VERCEL_AI_GATEWAY`). `LECTURAS.json` puede ser también una fila de `extractions` exportada, con
su `payload`.

El diff entre revisiones (`diff`, `ifcdiff`, `summary`) está en `python -m vellum revision`
([fase 06](fases/06-revision.md#comandos)).

## `compilar`

Hace con un fichero lo que el tramo IFC hace con una orden (`core/orquestador/ifc/proceso.py`). Deja en la carpeta de
salida (`out/compilar/<nombre>` por defecto):

```
ifc/<TAG>_rev<N>/<artifact_id>/model.ifc        el IFC, con los faults y el delta escritos
ifc/<TAG>_rev<N>/<artifact_id>/model_diff.ifc   con --anterior: el IFC de cambios
validacion.md                                   G08–G11, inspección G10 y faults
delta/                                          con --anterior: revision_diff.json, executive_summary.json, diff_ifc.json, changes.bcf
resumen.json                                    artifact_id, estado (VALIDATED · DRAFT · REJECTED), controles y rutas
```

- Con el mismo `--timestamp` el IFC sale igual byte a byte.
- `--ifc-anterior` usa el IFC ya compilado de la revisión anterior; sin él, se escribe desde `--anterior`.
- `--ref` es el IFC de referencia de G11; `--sin-ids` salta G09.
- No escribe en ningún almacén. Frente al tramo IFC: no enriquece el modelo con `equipment` ni con
  `processing_profiles` (se compila el JSON tal cual) y la revisión anterior es la que se pasa.

```bash
python -m vellum ficheros compilar contracts/ejemplos/EJ-V-0001_rev1.modelo.json
python -m vellum ficheros compilar rev2.modelo.json --anterior rev1.modelo.json --ref referencia.ifc --out out/v2
```

## Pruebas

`tests/core/test_ficheros.py` comprueba en cada ejecución que `contracts/esquemas/` está al día (si cambia un modelo,
`python -m vellum ficheros schemas` lo regenera) y que el backtest no empeora frente a `bench/inferencia_linea_base.json`.

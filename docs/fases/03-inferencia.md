# Fase 03 · Inferencia

JSON crudo (capa A, `extractions`) → JSON definitivo (capa B, `validated_extractions`) y preguntas mínimas.

Código: `src/vellum/fase03_inferencia/`. Viene de `ga2model/resolve/`, `ga2model/infer/` y `ga2model/validators/` de
hack-tc03 (ver [diferencias](#qué-cambia-respecto-a-hack-tc03)).

## Qué entra y qué sale

| Lee | Para qué |
|---|---|
| `extractions` | La extracción vigente de cada equipo y revisión (`payload`, capa A) y la de su otra revisión (herencia en los dos sentidos, grado D) |
| `pages`, `page_regions`, `text_spans`, `detected_tables`, `table_cells`, `page_tiles` | Lo que el extractor dejó en el plano y no pasó a lecturas: notas (plantillas de reglas), celdas de la tabla de boquillas, ángulos junto a las marcas, calidad de cada hoja y el recorte de cada evidencia. Por `doc_id` de los documentos del JSON crudo |
| `validated_extractions` | El definitivo de la revisión anterior (arrastre de lo leído) |
| `equipment` | Clase y tipo de soporte del maestro (mandan sobre lo visto en el plano) |
| `processing_profiles` | `required_fields` (cuenta `n_required_missing`) |
| `inference_rules` | Reglas de proyecto `APPROVED`, solo con `--proyecto` |

| Escribe | Qué |
|---|---|
| `validated_extractions` | 1 fila por extracción: el JSON definitivo (versión 0), su hash, cuántos campos puso cada quien (`n_fields_rules`, `n_fields_judge`), confianza global y triaje (`AUTO_APPROVED` · `NEEDS_REVIEW`) |
| `extracted_fields` | 1 fila con esa versión desglosada (`fields`): valor, unidad, evidencia, origen (EXTRACTOR · INFERENCE · JUDGE), base y grado, veredicto del juez y pregunta que decide cada campo |
| `review_questions` | Las preguntas mínimas: las que más avisos cierran, como mucho 3 para ingeniería (más la forma del equipo si no tiene apoyo en el plano) y una consulta técnica al cliente con los HOLD/TBD |
| `extractions` | `status` = `INFERRED`; las anteriores del mismo equipo y revisión, `SUPERSEDED` |

Todo en una transacción. El JSON definitivo se valida contra la capa B antes de escribir: si no cumple, no se escribe
nada. `extracted_fields` de la versión de la inferencia se escribe aquí porque lleva los veredictos del juez y los
enlaces a las preguntas, que solo existen al resolver; la fase 04 rellena con la misma función de core
(`core.contrato.capas.desglose.extracted_fields_row`) las versiones que no tengan fila.

Pasos de `resolve`: lecturas → `EquipmentModel` con la procedencia de cada valor (`a_to_em`) → propuestas de las
lecturas cruzadas y de las tablas de la fase 01 (`huecos`, `contexto_silver`) → capa de inferencia (`reglas`: grado A
física, B norma, C proyecto o empresa, D estadística; cada valor con su regla y su porqué) → capa B (`em_to_b`) →
juez opcional → preguntas y triaje. Todo determinista salvo el juez.

## El juez

Segunda opinión de Claude en los casos dudosos: conflictos entre lecturas, inferencias de grado D, datos no
garantizados con confianza baja y cifras provisionales. Nunca escribe números: con `DISAGREE` solo puede elegir otro
valor ya leído; si no, el valor no cambia y queda `REVIEW`. Las respuestas se guardan en caché por el hash de la
entrada, así que resolver otra vez el mismo JSON crudo no vuelve a llamar al modelo.

Apagado por defecto. Va por `vellum.core.ia` (API de Anthropic con `ANTHROPIC_API_KEY` o AI Gateway de Vercel con
`VERCEL_AI_GATEWAY`); modelo Opus, o el de `VELLUM_JUEZ_MODELO`. Para probar solo con Haiku: `VELLUM_LLM_OPUS=haiku`.
Caché en `VELLUM_JUEZ_CACHE` (por defecto `out/juez_cache`).

Probado de verdad el 28/11 con Haiku por el gateway sobre el ejemplo ficticio EJ-V-0001: en el conflicto de N3 (270°
del GA por visión, 265° del VESOR) eligió el 265° leído, pidió revisión en la cota inferida y en la proyección HOLD, y
el JSON siguió cumpliendo el contrato.

## Cómo se ejecuta

```bash
python -m vellum inferencia run                 # resuelve las extracciones vigentes sin definitivo
python -m vellum inferencia status
python -m vellum inferencia show --tag 62T02 --rev 2 [--json]
python -m vellum inferencia preguntas
```

`run`: `--tag`, `--extraction ID`, `--reprocess` (vuelve a resolver también las que ya tienen definitivo, cuando
cambia el resolutor; el definitivo anterior de esa extracción y sus preguntas abiertas pasan a `SUPERSEDED`),
`--juez [--juez-modelo opus|sonnet|haiku]`, `--proyecto P` y `--dry-run`. Como en las fases 01 y 02,
`--almacen local:<carpeta>` trabaja sin red.

## Tests

```bash
.venv/bin/python -m pytest tests/fase03_inferencia
```

`test_tablas.py` prueba `run_extraction` sobre el almacén (local y, con `VELLUM_TEST_DATABASE_URL`, Postgres con sus
claves foráneas) con el ejemplo ficticio EJ-V-0001: las tres tablas, los enlaces campo ↔ pregunta, `SUPERSEDED`,
volver a resolver, herencia entre revisiones, el juez con un cliente falso y el CLI. El resto (`test_resolutor.py`,
`test_reglas.py`, `test_gap_resolver.py`, `test_contexto_silver.py`, `test_resolutor_geometria.py`,
`test_declash_fondo_al_eje.py`) viene de hack-tc03; los que usan los JSON crudos reales del contrato los leen de
`VELLUM_DATOS/contratos/reales` (fuera de git) y sin ellos se omiten.

**Equivalencia con hack-tc03 (28/11).** Con la fase 01 y la 02 de vellum sobre los 10 vessels del reto en local,
`inferencia run` resuelve las 20 extracciones (20 de 20 `OK`, como en Databricks). El `run_extraction` de hack-tc03,
leyendo las mismas tablas en el mismo orden y con la misma fecha, da el mismo JSON definitivo, las mismas preguntas, el
mismo desglose y los mismos recuentos en los 20 casos (descontando los nombres de tabla de las citas, ver abajo).

## Qué cambia respecto a hack-tc03

| hack-tc03 | vellum |
|---|---|
| `ga2model/resolve/silver.py` con un `store` (`SparkStore`, `LocalStore`) y tablas `silver.*`, `bronze.*`, `ref.*`, `ops.review_questions` | `tablas.py` sobre `core/almacen`, todo en `public`; lee por columnas (sin traer todos los `payload`) y escribe en una transacción |
| Notebook `31_fase03_validacion.py` (Spark, widgets, esquema de pruebas) | `python -m vellum inferencia run` |
| Juez por Azure AI Foundry o los endpoints de Databricks, con la clave en un secret scope (`GA2M_JUDGE_*`) | Juez por `vellum.core.ia` (Anthropic o AI Gateway de Vercel); `VELLUM_JUEZ_MODELO`, `VELLUM_JUEZ_CACHE`; `core.ia` gana la familia `opus` |
| Volver a resolver una extracción dejaba dos definitivos `VALIDATED` de la misma extracción | El anterior pasa a `SUPERSEDED` (y sus preguntas abiertas): un solo definitivo vigente por extracción |
| `rows.py` con el desglose y la fila de `validated_extractions` | El desglose (`extracted_fields_row`, `fields`, `counts`) pasa a `core.contrato.capas.desglose`; `filas.py` se queda con `validated_extraction_row` |
| Citas con capa en el JSON: `silver.text_spans:<id>`, `silver.table_cells:<id>`, `bronze.equipment`, `ga2model.resolve.gap_resolver` | `text_spans:<id>`, `table_cells:<id>`, `equipment`, `resolutor.gap_resolver` |
| `infer/` · `rules/` · `engine` · `registry` · `notes` · `diagnosis` · `report` · `revisions` | `reglas/` · `catalogo/` · `motor` · `registro` · `notas` · `diagnostico` · `informe` · `revisiones` |
| `resolve/` · `pipeline` · `gaps` · `questions` · `project_rules` · `silver_context` · `judge` | `resolutor/` · `proceso` · `huecos` · `preguntas` · `reglas_proyecto` · `contexto_silver` · `juez` |
| `validators/engineering.py` | `validadores/ingenieria.py` |

Las rutas de módulo cambian; los nombres de funciones y clases, no (`resolve`, `run_extraction`, `infer`,
`run_checks`, `validate_model`…).

## Pendiente

- Contestar preguntas (`answer_questions` de hack-tc03: la respuesta crea una versión en `modified_extractions`): es el
  bucle de revisión. Las funciones que usa (`apply_answers`, `close_answered`) siguen en `resolutor.preguntas`.
- Los gates de calidad (`ga2model/quality/`, en `calidad/`): no estaban en el camino hasta `validated_extractions`.
- ~~La cola hacia el motor IFC y el disparo de la fase 04 al escribir un definitivo~~: hecho, el worker
  (`ops.jobs`, etapas INFER e IFC; ver [`../orquestador.md`](../orquestador.md#worker)).
- `a_to_em.py`, `em_to_b.py` y `gap_resolver.py` siguen enteros: son una función o una clase de cientos de líneas, y
  partirlos es refactorizar, no migrar.

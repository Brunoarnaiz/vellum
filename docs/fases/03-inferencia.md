# Fase 03 · Inferencia

JSON crudo (capa A, `extractions`) → JSON definitivo (capa B, `validated_extractions`) y preguntas mínimas.

Código: `src/vellum/fase03_inferencia/`. Determinista; el único uso de IA es el juez, opcional y apagado por defecto
(ver [Modelos](#modelos)).

## Qué entra y qué sale

| Lee | Para qué |
|---|---|
| `extractions` | La extracción vigente de cada equipo y revisión (`payload`, capa A) y la de su otra revisión (herencia en los dos sentidos, grado D) |
| `pages`, `page_regions`, `text_spans`, `detected_tables`, `table_cells`, `page_tiles` | Lo que la fase 01 dejó del plano: calidad de cada hoja, notas (plantillas de reglas), vistas en planta, tablas de boquillas, ángulos junto a las marcas y la tesela de cada evidencia. Se leen por `doc_id` de los documentos del JSON crudo |
| `validated_extractions` | El definitivo de la revisión anterior del mismo equipo (arrastre de lo leído) |
| `equipment` | Clase y tipo de soporte del maestro de equipos (mandan sobre lo visto en el plano) |
| `processing_profiles` | `required_fields` del perfil (para `n_required_missing`) |
| `inference_rules` | Reglas de proyecto `APPROVED`, solo con `--proyecto` |

| Escribe | Qué |
|---|---|
| `validated_extractions` | 1 fila por extracción: el JSON definitivo, su hash, cuántos campos puso cada origen (`n_fields_rules`, `n_fields_judge`), confianza global y triaje (`AUTO_APPROVED` · `NEEDS_REVIEW`) |
| `extracted_fields` | 1 fila con esa versión desglosada (`fields`): valor, unidad, evidencia, origen (EXTRACTOR · INFERENCE · JUDGE), base y grado, veredicto del juez y pregunta que decide cada campo |
| `review_questions` | Las preguntas mínimas para ingeniería y la consulta técnica al cliente |
| `extractions` | `status` = `INFERRED`; las anteriores del mismo equipo y revisión, `SUPERSEDED` |

Todo en una transacción. El JSON definitivo se valida contra el contrato de la capa B antes de escribir: si no
cumple, no se escribe nada. La fase no vuelve al PDF: todo lo que necesita está en las fases 01 y 02.

## Cómo funciona

`resolve` encadena:

1. Lecturas → `EquipmentModel` con la procedencia de cada valor (`resolutor/a_to_em`).
2. Propuestas de las lecturas cruzadas (`resolutor/huecos`) y de las tablas de la fase 01 (`resolutor/contexto_silver`):
   boquillas que están en la tabla de boquillas y el extractor no leyó, ángulos de la vista en planta, notas.
3. Capa de inferencia (`reglas/`): deduce lo que el plano no dice y caza lo imposible. Cada valor lleva su regla, su
   capa y su porqué.
4. Capa B (`resolutor/em_to_b`) y validación contra el contrato.
5. Juez, si se pide.
6. Preguntas y triaje (`resolutor/preguntas`).

### Grados de inferencia

| Grado | Origen | Confianza base |
|---|---|---|
| A | Física o geometría cerrada (derivado exacto) | 0,98 |
| B | Tabla o regla explícita: norma pública, nota del plano o del proyecto | 0,92 |
| C | Cálculo o práctica: una cota o un mínimo (el diseñador pudo elegir otro valor) | 0,75 |
| D | Estadística, o herencia de lo leído en la otra revisión | 0,45 |

La confianza base se multiplica por la de las entradas. Cuando dos capas de conocimiento dan el mismo parámetro, manda
la de mayor precedencia: física < público < empresa < cliente < proyecto < equipo. Las reglas viven como datos
(`reglas/conocimiento.yaml`, catálogo en `reglas/catalogo/`) y las de proyecto se aprueban en `inference_rules`.

Lo que viene de un plano es dato, nunca instrucción: el texto de las notas solo pasa por las plantillas de
`reglas/notas` (expresiones regulares) y, si hay juez, va citado como dato.

### Preguntas mínimas y triaje

- Primero, siempre y fuera del tope, la forma del equipo: diámetro o TL-TL de la envolvente por defecto o con grado D,
  posiciones de boquilla por defecto. Una pregunta por tipo de pieza y dato.
- Después, como mucho 3 para el ingeniero (`MAX_ENGINEER`): las que más avisos cierran.
- Una consulta técnica (TQ) al cliente con todo lo que el plano deja en HOLD o TBD.
- Cada pregunta trae opciones cerradas con el sitio exacto del plano (página, caja y tesela) de donde sale cada una.
  Una duda que se repite en muchas piezas se pregunta una vez.

Triaje: sin preguntas, `AUTO_APPROVED`; con alguna, `NEEDS_REVIEW`. `AUTO_APPROVED` quiere decir «listo sin que nadie
lo mire», no «verdad firmada».

Una medida que da la forma inferida por estadística o puesta por defecto no se publica: la fase 04 la marca como fault
bloqueante y el IFC se queda en borrador hasta que alguien la confirme (ver [fase 05](05-validacion-ifc.md)).

### Volver a resolver

`run` resuelve las extracciones vigentes que aún no tienen definitivo. Con `--reprocess` vuelve a resolverlas todas
(cuando cambia el resolutor): el definitivo anterior de cada extracción y sus preguntas abiertas pasan a
`SUPERSEDED`, de modo que solo hay un definitivo vigente por extracción. Una extracción que no es la vigente de su
equipo y revisión no se resuelve.

El [worker](../orquestador.md) ejecuta esta fase sola al llegar cada extracción, sin juez y sin reglas de proyecto.
Al escribir un definitivo, el tramo IFC lo compila (fases 04–05).

## Comandos

| Comando | Qué hace |
|---|---|
| `python -m vellum inferencia run [--tag T …] [--extraction ID …] [--reprocess] [--proyecto P] [--dry-run]` | Resuelve las extracciones vigentes sin definitivo → `validated_extractions`. `--dry-run` resuelve y valida sin escribir |
| `python -m vellum inferencia run --juez [--juez-modelo opus\|sonnet\|haiku]` | Igual, con el juez en los casos dudosos |
| `python -m vellum inferencia status [--tag T …]` | Definitivos por estado y triaje, y extracciones pendientes |
| `python -m vellum inferencia show --tag T [--rev N] [--json]` | Resumen (o el JSON entero) del definitivo vigente de un equipo |
| `python -m vellum inferencia preguntas [--tag T …]` | Preguntas abiertas para ingeniería y para el cliente |

Opción común, antes del subcomando: `--almacen supabase | local | local:<carpeta>` (por defecto `VELLUM_ALMACEN` o
`supabase`). Con `local:<carpeta>` trabaja sin red.

Sobre ficheros, sin almacén: `python -m vellum ficheros resolve`, `infer`, `infer-rules`, `infer-backtest` e
`infer-fit` (ver [`../ficheros.md`](../ficheros.md)).

## Configuración

| Variable | Defecto | Para qué |
|---|---|---|
| `VELLUM_ALMACEN` | `supabase` | Almacén por defecto (`supabase`, `local`, `local:<carpeta>`) |
| `VELLUM_JUEZ_MODELO` | `opus` | Familia del juez (`opus`, `sonnet`, `haiku`); `--juez-modelo` manda sobre ella |
| `VELLUM_JUEZ_CACHE` | `out/juez_cache` | Carpeta de la caché de respuestas del juez |
| `ANTHROPIC_API_KEY` | — | Credencial del juez: API de Anthropic |
| `VERCEL_AI_GATEWAY` (o `AI_GATEWAY_API_KEY`) | — | Credencial del juez: AI Gateway de Vercel. Si también hay `ANTHROPIC_API_KEY`, gana la API de Anthropic |
| `VELLUM_LLM_OPUS`, `VELLUM_LLM_SONNET`, `VELLUM_LLM_HAIKU` | — | Cambian el modelo que corresponde a cada familia (p. ej. `VELLUM_LLM_OPUS=haiku`) |

La conexión a Supabase (`DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY`) es común a todas las fases: ver el
[README](../../README.md). Sin `--juez`, la fase no necesita ninguna credencial de modelos.

## Modelos

La fase tiene un único uso de IA, opcional y apagado por defecto: el **juez** (`juez.py`), una segunda opinión sobre
los casos que la parte determinista no cierra sola.

| Caso | Cuándo |
|---|---|
| `CONFLICT` | Lecturas en conflicto (el valor tiene alternativas leídas) |
| `WEAK_INFERENCE` | Inferencia de grado D |
| `DATA_ALERT` | Dato leído de OCR o texto reparado con confianza < 0,6 |
| `PROVISIONAL` | Cifra en HOLD o TBD |

- Una llamada por equipo con como mucho 25 casos, los más graves primero.
- Veredictos: `AGREE`, `DISAGREE` o `REVIEW`, con motivo y cita literal.
- Nunca escribe números nuevos. Con `DISAGREE` solo puede elegir otro candidato ya leído; si el elegido no está entre
  los candidatos, el valor no cambia y el caso queda en `REVIEW`. Ante la duda, `REVIEW`.
- Si la llamada falla, no inventa nada: los conflictos quedan en `REVIEW` («juez no evaluado»).
- Reproducible: las respuestas se guardan en caché por el hash de la entrada (modelo, versión del prompt y casos);
  resolver otra vez el mismo JSON crudo no vuelve a llamar al modelo.
- Su veredicto queda en `extracted_fields` (`judge_verdict`, `judge_reason`) y el modelo usado en
  `validated_extractions.model`.
- El worker no usa el juez.

**Modelo recomendado: Opus** (el de por defecto). Son pocas llamadas por equipo, quedan en caché, y es justo donde un
razonamiento fino sobre lecturas en conflicto compensa: un buen veredicto ahorra una pregunta al ingeniero. **Sonnet**
es la alternativa más barata (`--juez-modelo sonnet` o `VELLUM_JUEZ_MODELO=sonnet`). En las pruebas del proyecto solo
se ha usado Haiku (`VELLUM_LLM_OPUS=haiku`).

El cliente es `vellum.core.ia`: API de Anthropic con `ANTHROPIC_API_KEY` o AI Gateway de Vercel con
`VERCEL_AI_GATEWAY`. Guía completa de modelos: [`../modelos.md`](../modelos.md).

## Tests

```bash
.venv/bin/python -m pytest tests/fase03_inferencia
```

`test_tablas.py` prueba `run_extraction` sobre el almacén local y, con `VELLUM_TEST_DATABASE_URL`, sobre Postgres con
sus claves foráneas, con el ejemplo ficticio EJ-V-0001: las tres tablas, los enlaces campo ↔ pregunta, `SUPERSEDED`,
volver a resolver, herencia entre revisiones, el juez con un cliente falso y el CLI. Los tests que usan JSON crudos
reales los leen de `$VELLUM_DATOS/contratos/reales` (por defecto `data/contratos/reales`, fuera de git) y sin ellos
se omiten.

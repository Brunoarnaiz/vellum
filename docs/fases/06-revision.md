# Fase 06 · Revisión

Delta entre revisiones, Datum y su API.

Código: `src/vellum/fase06_revision/`. El **delta** (`delta/`) va en el camino al IFC publicado; **Datum**
([`datum/`](#datum-datum)) es el asistente de la web, con su API (`api/`). El delta viene de `ga2model/diff/`,
`ga2model/impact/` y la parte de revisiones de `compile_and_inspect_bundle` (`ga2model/ifc/tables.py`) de hack-tc03.

## Qué entra y qué sale

| | |
|---|---|
| Entra | El modelo de la revisión anterior ya compilada y el de la actual; para comparar los IFC, el compilado (fase 04) y el de la anterior; para el BCF, el `Assembly` del modelo (fase 04) |
| Sale | El `RevisionDelta` que se escribe en el IFC (cambios por causa raíz, pendientes y administrativos, con sus disciplinas), la fila de `revision_diffs` y en `reports/<json_id>/<artifact_id>/`: `changes.bcf`, `revision_diff.json`, `diff_ifc.json` y `executive_summary.json` |

`revision_diffs.diff_ifc_uri` apunta al `model_diff.ifc` del bucket `ifc` (lo escribe la fase 04) y `bcf_uri` al
`changes.bcf` de `reports`. `changes_json`, `ifc_diff_json` y `summary_json` son `jsonb`.

## Módulos (`delta/`)

| Módulo | Qué hace |
|---|---|
| `semantica` | Diff semántico entre dos `EquipmentModel`: empareja por marca y campo, compara en SI con tolerancias (`tolerancias.yaml`), separa renombrados y administrativos, deja pendiente lo de baja confianza y agrupa por causa raíz (faldón +150 → elevaciones +150 es un cambio). `diff_ifc`: IFC↔IFC por GlobalId (colocación y psets) |
| `ifc_completo` | IFC↔IFC con IfcDiff, geometría incluida; ignora los psets de procedencia (extra `delta`) |
| `impacto` | Resumen ejecutivo: disciplinas, entregables, horas y coste estimados (`reglas_impacto.yaml`, versionadas), cartera y PDF de una página |
| `bcf` | Incidencias BCF 2.1, una por cambio, con la disciplina en `Labels` y una cámara que mira a la pieza |
| `revision` | `delta_revision` (el delta que va al IFC), `comparar` (resumen, IFC↔IFC, BCF, informes y fila) y `guardar_delta` |

CLI: `python -m vellum revision diff|ifcdiff|summary` sobre ficheros (`EquipmentModel` o capa B).

## Cómo se encadena

Lo hace el tramo IFC del orquestador ([`../orquestador.md`](../orquestador.md)); a mano:

```python
from vellum.fase06_revision.delta import comparar, delta_revision, guardar_delta

comp = compilar_version(db, "VALIDATED", json_id, revision_anterior=anterior.model,
                        diferenciar=delta_revision, ...)                            # fase 04
v = validar(comp.ifc_path, comp.model, comp.assembly, ...)                          # fase 05
escribir_ifc_cambios(comp, v.fault_report)                                          # fase 04
d = comparar(comp.model, anterior.model, comp.revision_delta, ifc=comp.ifc_path,
             ifc_previo=ifc_revision_anterior(comp, ifc_del_artefacto_anterior),
             assembly=build_assembly(comp.model), artifact_id=comp.artifact_id,
             previous_artifact_id=anterior.artifact_id, carpeta=comp.uri.rsplit("/", 1)[0],
             compared_at=comp.created_at, diff_ifc_uri=comp.diff_uri, equipment_id=...)
guardar_compilacion(db, comp); guardar_validacion(db, v); guardar_delta(db, d)
```

## Diferencias con hack-tc03

- Mismas salidas que el original: en 12 pares de revisiones (una boquilla en cada familia, faldón, boquilla añadida y
  quitada, sin cambios y un ejemplo de la capa B) salen iguales `artifact_id`, la fila de `revision_diffs`,
  `model.ifc`, `model_diff.ifc`, los tres informes y el BCF (salvo su fecha).
- `write_bcf` recibe el `Assembly` en vez de construirlo: la fase 06 no importa de la fase 04. El autor del BCF y los
  textos del resumen dicen «Vellum»; las claves del JSON (`review_minutes_ga2model`…) no cambian.
- `summary --bcf` ya no está en la CLI: el BCF sale con el IFC en el tramo IFC.

## Datum (`datum/`)

El asistente: responde sobre los planos con el valor exacto de `extracted_fields` y su evidencia (página y recuadro).
Viene de `chat/`, `chatbot/` y `rag/` de hack-tc03 (unas 9.000 líneas sin tests) y se ha migrado **por tramos**: consulta, modificaciones, la API para la web (con los PDF adjuntos y `crear_html`).
El servidor MCP no se hace: no hace falta.

| Módulo | Qué hace |
|---|---|
| `consulta/` | Del texto del ingeniero al campo: TAG, revisión y marca por coincidencia exacta; el dato por un diccionario cerrado (`conceptos`); si no está en el JSON, busca en las tablas y el texto del documento de origen. Las 5 herramientas: `consultar_campo`, `buscar_boquilla_por_servicio`, `buscar_en_documento`, `ver_evidencia`, `listar_conceptos` |
| `modificaciones/` | Cambiar datos de un equipo como versión nueva del JSON: `planificador` (instrucción → plan, determinista), `aplicador` (plan → versión que cumple el contrato), `versiones` (árbol, guardar y quién puede) y las 3 herramientas: `ver_versiones`, `planificar_modificacion`, `aplicar_modificacion` |
| `adjuntos` | PDF adjuntos al chat y su alta como plano o revisión por la Edge Function `documents-upload`: `planificar_alta_documento` y `registrar_documento` (tras «Registrar») |
| `html` | `crear_html`: un informe HTML que la web ofrece para descargar |
| `guias/` | Guías (skills) en Markdown: `ficha_equipo` (entra sola si hay un plano abierto en la web), `documentos` (entra sola con un adjunto), `boquillas`, `evidencia`, `comparar_revisiones`, `modificaciones` |
| `catalogo` | `datum_tools`: `publicar` lleva el catálogo del código a la tabla; cada turno lee el activo. Una herramienta que escribe no corre sin su guía delante |
| `modelo` | Una vuelta en streaming por `core.ia` (API de Anthropic o AI Gateway de Vercel), por familias; Haiku por defecto (`VELLUM_DATUM_MODELO`) |
| `bucle` | Un turno: herramientas en paralelo, guías, coste y tope de contexto |
| `sesiones` | `datum_sessions`: cada conversación es de su usuario (`user_id` de Supabase Auth) |
| `turno` | Un turno de principio a fin; lo usan la CLI y la API |
| `../api/` | La API HTTP de la web (FastAPI): ver abajo |

Tablas (migración `20261129120000_datum`): `datum_tools` (herramientas y guías; la web lee las activas) y
`datum_sessions` (conversaciones; cada usuario lee solo las suyas). Escribe la API con la clave secreta. Los PDF
adjuntos esperan en el bucket privado `datum` (migración `20261129160000_datum_adjuntos`, sin políticas).

```bash
python -m vellum datum publicar                       # catálogo del código → datum_tools (--ver: sin escribir)
python -m vellum datum catalogo                       # lo activo en la tabla
python -m vellum datum preguntar "presión de diseño de 80V01 rev 2" [--email ana@x.es] [--sesion ID]
python -m vellum datum preguntar "sube la N1 200 mm" --email ana@x.es                 # planifica: sale el plan-…
python -m vellum datum preguntar "adelante" --email ana@x.es --sesion ID --permitir plan-…   # el botón «Aplicar»
python -m vellum datum servir [--puerto 8000]         # la API de la web en local (uvicorn)
```

`--almacen local:<carpeta>` va antes de la orden. Con `--email` la conversación se guarda (el correo tiene que estar
en `app_users`). `preguntar` llama al modelo.

### Cómo se modifica un equipo

1. `planificar_modificacion` calcula la versión nueva sobre la de base (la cabeza de la rama más reciente, o la que
   se pida) sin escribir nada, y la enseña con un `plan_id`; sale la tarjeta «Aplicar» (evento `permiso`).
2. El usuario pulsa «Aplicar» (en la CLI, `--permitir`). Ese botón vale una vez y solo para ese plan; decirlo con
   palabras no basta.
3. `aplicar_modificacion` recalcula el plan sobre la misma base (inmutable): si no saliesen los mismos cambios, no
   guarda. Además, el usuario tiene que poder escribir en algún plano del equipo (ADMIN, dueño o miembro con WRITE:
   la regla de `sec.puede_escribir_plan`).
4. Se guarda la fila de `modified_extractions` (y la versión 0 pasa a MODIFIED). El IFC y la fila de
   `extracted_fields` los hace el worker, al que despierta esa fila (etapa IFC; a mano, `python -m vellum ifc run`);
   hasta entonces la consulta da los valores de antes.

Cada versión se valida con `capas.validate_model` y se firma con `capas.model_sha256` (lo que recalcula el motor
IFC) antes de guardarla. Para quitar la escritura sin desplegar: `enabled = false` en la fila
`aplicar_modificacion` de `datum_tools`.

### La API para la web (`api/`)

`POST /api/chat` es un turno en streaming (SSE): `session`, `thinking_start`/`thinking` (el razonamiento resumido de
cada vuelta), `tool`/`tool_input`/`tool_result`/`evidence` (cada herramienta con sus argumentos, su resultado y su
tiempo), `skill`, `permiso` (la tarjeta con el botón), `text`, `step`, `done` (tokens, coste, contexto) y `error`;
cada 15 s sin eventos, un `: latido`. Si la web corta el stream (Esc), el turno se cancela. Además:
`GET /api/chat/modelos`, `/tools`, `/sesiones`, `/sesiones/{id}`, `POST /api/chat/adjuntos`,
`DELETE /api/chat/adjuntos/{id}` y `GET /api/salud`. Es el contrato de `apps/web/src/chat/sse.ts`.

- **Quién llama.** El JWT de Supabase del usuario (`Authorization: Bearer`), validado por el propio Supabase Auth
  (`/auth/v1/user`, recordado un minuto).
- **Lecturas como el usuario.** `core.almacen.AlmacenUsuario` lee con `role = authenticated` y sus claims (como
  PostgREST): Datum solo habla de los planos que ve. Lo que se guarda (su conversación, la versión nueva tras
  «Aplicar» si puede escribir en el plano, el alta tras «Registrar») va con el almacén de servicio.
- **Varios procesos.** Cada petición abre y cierra sus conexiones; añadir mensajes a una conversación es un solo
  `UPDATE … messages || …` (`Almacen.anadir`), así que dos procesos no se pisan.
- **Adjuntos sin pasar por la API.** Vercel corta los cuerpos a 4,5 MB: la API da sitio y una URL firmada del bucket
  `datum` y el navegador sube el PDF directo a Storage (con su SHA-256, páginas y el texto del principio, por pdf.js).
- **El «Aplicar» del chat** va por la API de Datum (recalcula el plan y lo valida con el contrato en Python);
  la Edge Function `review-apply`, para las respuestas a preguntas de la pantalla de revisión, está diseñada y sin
  código.

Despliegue: un proyecto de Vercel en tu cuenta (Python; la región, en `apps/datum-api/vercel.json`, junto a la de
tu Supabase) con `apps/datum-api/desplegar.sh`, que monta solo `core` y `fase06_revision/{api,datum}` (sin
ifcopenshell ni numpy). Variables del proyecto, las de tu Supabase y tu clave de modelos: `DATABASE_URL`,
`SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `SUPABASE_PUBLISHABLE_KEY`, `VERCEL_AI_GATEWAY` (o `ANTHROPIC_API_KEY`),
`VELLUM_DATUM_MODELO`, `VELLUM_CACHE_DIR=/tmp/vellum` y `VELLUM_DATUM_ORIGENES` con la URL de tu web (sin ella, la API
solo acepta localhost:5173). En la web, `VITE_DATUM_API_URL` con la URL de la API. Después, `python -m vellum datum
publicar` carga las herramientas y guías en la tabla `datum_tools` de tu proyecto.

El razonamiento que se ve es el **resumen** que da la API (`display: "summarized"`), y la API lo escribe en inglés
aunque el prompt pida español (comprobado con Haiku: la instrucción no lo cambia).

### Adjuntos y `crear_html`

Un PDF adjunto en el chat entra en la cola del turno como `[Adjunto] «nombre» · adjunto_id=…` y trae la guía
`documentos`. El modelo saca el TAG y el tipo del nombre (`GAD_<TAG>_revN`…) o del texto; `planificar_alta_documento`
decide revisión siguiente (si hay un plano vigente de ese equipo y tipo) o plano nuevo y se lo pregunta a
`documents-upload` (`accion: plan`) con el JWT del usuario: la lógica de planos y los permisos son los de los botones
«Subir revisión» y «Subir plano», sin importar la fase 01. Tras «Registrar», `registrar_documento` hace `subir` →
Storage → `confirmar`; si la ruta ya no es la planificada (entró otra revisión), no escribe nada. `crear_html` viene
tal cual de hack-tc03: el HTML va en la llamada y la web lo enseña con «Descargar» y vista previa aislada.

### Cómo se ha comprobado

- Consulta: misma salida que hack-tc03 en 88 de 88 llamadas sobre el plano sintético (la batería de 60 preguntas con
  respuesta conocida y 28 casos límite de las 5 herramientas), sin ninguna confusión.
- El acceso a datos era SQL de Databricks; aquí lee por `core.almacen` y lo fijan tests propios (versión vigente por
  revisión, documentos, evidencia, búsqueda por marca, por cabecera y la línea a la derecha de un texto).
- Chat con un modelo falso (catálogo, bucle, sesiones, CLI) y migración con RLS en Postgres.
- De punta a punta con Haiku real por el AI Gateway: dos herramientas en paralelo, guía por herramienta, continuación
  de la conversación con el razonamiento firmado reenviado tal cual (0,002 USD).
- Modificaciones: el planificador da el mismo plan que hack-tc03 en 33 de 33 instrucciones (relativas, absolutas,
  compuestas, con unidades, imposibles y sin sentido) sobre `EJ-V-0001`; el aplicador, la misma versión en 18, el
  mismo rechazo en 3, y en las 7 restantes solo difiere en las correcciones de abajo.
- Una versión guardada por Datum compila en el tramo IFC, se desglosa en `extracted_fields` y la consulta devuelve
  el valor nuevo (test de punta a punta). Guardar y listar versiones, también en Postgres.
- Con Haiku real: planificar → tarjeta → «Aplicar» guarda una versión válida; un «te doy permiso» de palabra no
  guarda nada (0,002 USD).
- API con modelo falso: streaming con razonamiento y herramientas en orden, sesiones de cada usuario, 401/503, el
  JWT (caducado, anónimo, rechazado, recordado) y el flujo entero de un adjunto (sitio → subida → plan → «Registrar»
  → alta) contra una `documents-upload` falsa. En Postgres: `AlmacenUsuario` solo ve lo suyo y no escribe, aguanta
  lecturas en paralelo, y cuatro procesos añadiendo a la vez a una conversación dejan los 100 mensajes.
- En el navegador, contra un Supabase local con `EJ-V-0001` y Haiku (≈0,02 USD): pregunta con el razonamiento de
  cada vuelta y las herramientas a la vista, planificar → «Aplicar» → versión en `modified_extractions`, reabrir la
  conversación (se repinta igual), adjuntar un PDF → «Registrar» (Edge Function real) y `crear_html`. La prueba
  destapó que las herramientas en paralelo cruzaban transacciones en la misma conexión: arreglado con un candado.

### Diferencias con hack-tc03

- **El historial solo crece.** Sin la poda, la compactación ni la ventana de 20 turnos: borraban razonamiento y
  resultados antiguos, y los modelos 5.5 ligan su razonamiento a la conversación (y tienen 1M de contexto). Si una
  conversación se acerca al tope (`VELLUM_DATUM_LIMITE_CONTEXTO`, 800k), el turno no se envía y se pide empezar otra.
- **Sin vectores.** El chat creaba el consultor sin vectorizador, así que las respuestas no cambian; las guías se
  eligen por disparador, por `load_skill` o por la herramienta. Sin embeddings en `datum_tools`.
- **Una sola identidad** en el prompt («Eres Datum»); hack-tc03 juntaba dos.
- Sin las fuentes de prueba de lecturas del extractor: un equipo sin `extracted_fields` responde SIN_DATOS.
- `publicar` no reactiva lo que se apagó a mano en `datum_tools`.
- Haiku por defecto mientras las pruebas sean solo con Haiku (hack-tc03 usaba Opus); a revisar para producción.
- **Las versiones modificadas cumplen el contrato.** El aplicador de hack-tc03 escribía JSON que no pasaban
  `capas.validate_model` en 11 de 13 instrucciones de prueba: `u` y `raw` en parámetros geométricos, «°C» en vez de
  `degC`, boquillas nuevas sin `kind`, `dn` ni medidas de norma y fuera del orden D8. Ahora la boquilla nueva sale
  como la pondría la fase 03 (medidas de `core.normas`, lo no dicho como DEFAULT con aviso DEFAULT_USED); cambiar
  tamaño, clase o schedule recalcula DN, cuello y brida si son de norma (antes se quedaban con el tamaño viejo y
  Datum contestaba el DN anterior); borrar una boquilla quita sus avisos y el valor del ingeniero quita el
  DATA_ALERT de su parámetro.
- **Planes sin memoria del proceso.** En hack-tc03 vivían en memoria y se perdían al reiniciar o con varios
  procesos; aquí quedan en la conversación y se recalculan al aplicar.
- Aplicar pide poder escribir en un plano del equipo (en hack-tc03 bastaba con verlo). Sin cola `ops.ifc_jobs`
  (la recompilación la dispara la propia fila nueva, ver [orquestador](../orquestador.md#worker)) y sin el interruptor de solo lectura (`enabled = false` en `datum_tools` hace lo mismo).
  `chatbot_model` guarda el modelo del asistente (hack-tc03 ponía «deterministic»).

### Tramos

1. ~~Consulta~~.
2. ~~Modificaciones~~.
3. ~~API~~ (`api/`), con adjuntos y `crear_html`.
4. MCP (`mcp/`, de `ga2mcp/`): no se hace, no hace falta.

No se migran: el respaldo por vectores, `SqliteStore`, el planificador con LLM (sus modos daban 400 en Sonnet y
Opus 5.5), la ruta `EquipmentModel` del aplicador (la fase 03 solo escribe capa B), la orden de `ops.ifc_jobs`, Perplexity (sin clave en producción), el handler `sql`, `dashboard/disparo.py` (Jobs de Databricks),
`/api/chat/salud`, `rag/indice.py` (lo hace `core/contrato/capas/desglose.py`), `rag/chat.py`, `chatbot/api.py`
(nunca se montaba) y las CLIs de desarrollo de `rag` y `chatbot`.

## Sin migrar

- El banco sintético de revisiones (`ga2model/synth/`): no está en el camino al IFC y usa los validadores de la fase 03.
- De Datum, el servidor MCP (`mcp/`): no hace falta.

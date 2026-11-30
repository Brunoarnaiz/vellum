# Fase 06 · Revisión

Compara cada revisión de un equipo con la anterior y da Datum, el asistente de la web.

Código: `src/vellum/fase06_revision/`.

| Parte | Carpeta | Qué hace |
|---|---|---|
| Delta | `delta/` | Diff semántico, IFC↔IFC, resumen de impacto, BCF y la fila de `revision_diffs`. Va en el camino al IFC publicado |
| Datum | `datum/` | El asistente: consulta los planos con su evidencia y guarda modificaciones auditadas. Opcional: el camino PDF → IFC no lo necesita |
| API de Datum | `api/` | La API HTTP (FastAPI) que usa el chat de la web |

## Delta entre revisiones

### Qué entra y qué sale

| | |
|---|---|
| Entra | El modelo de la revisión actual y el de la anterior ya compilada; para comparar los IFC, el compilado (fase 04) y el de la anterior; para el BCF, el `Assembly` del modelo (fase 04) |
| Sale | El `RevisionDelta` que se escribe en el IFC (cambios por causa raíz, pendientes y administrativos, con sus disciplinas), la fila de `revision_diffs` y, en el bucket `reports`, `<json_id>/<artifact_id>/`: `changes.bcf`, `revision_diff.json`, `diff_ifc.json` y `executive_summary.json` |

`revision_diffs.diff_ifc_uri` apunta al `model_diff.ifc` del bucket `ifc` (lo escribe la fase 04) y `bcf_uri` al
`changes.bcf` de `reports`. `changes_json`, `ifc_diff_json` y `summary_json` son `jsonb`.

### Cómo funciona

El delta se hace en dos momentos, porque el motor IFC lo necesita para escribir el IFC:

1. `delta_revision(previo, modelo)`, antes de compilar: el diff semántico con las disciplinas de cada cambio. Entra
   en el IFC de la fase 04 (pset `GA2M_RevisionDiff`).
2. `comparar(...)`, con el IFC ya compilado y validado: resumen de impacto, IFC↔IFC por GlobalId con el de la
   revisión anterior, BCF, informes y la fila de `revision_diffs`.

`guardar_delta` sube los informes y guarda la fila. Va después de guardar la compilación y la validación:
`revision_diffs.artifact_id` apunta a `ifc_artifacts`. Quién es la revisión anterior y en qué orden se llama todo lo
decide el tramo IFC del [orquestador](../orquestador.md) (`core/orquestador/ifc/proceso.py`).

- **Determinista.** Todos los números salen del `RevisionDelta` y de ficheros versionados: tolerancias en
  `tolerancias.yaml`, disciplinas, entregables y horas en `reglas_impacto.yaml`. Las horas van marcadas como
  ESTIMACIÓN; el coste y el plazo solo salen con parámetros reales (tarifa, horas por día).
- **Por causa raíz.** Faldón +150 → elevaciones +150 es un cambio, no muchos.
- **Baja confianza = pendiente.** Un cambio de confianza baja sale como «pendiente de confirmar» y no cuenta.

### Módulos (`delta/`)

| Módulo | Qué hace |
|---|---|
| `semantica` | Diff semántico entre dos `EquipmentModel`: empareja por marca y campo, compara en SI con tolerancias, separa renombrados y administrativos, deja pendiente lo de baja confianza y agrupa por causa raíz. `diff_ifc`: IFC↔IFC por GlobalId (colocación y psets) |
| `ifc_completo` | IFC↔IFC con IfcDiff, geometría incluida; ignora los psets de procedencia. Necesita el extra `delta` |
| `impacto` | Resumen ejecutivo: disciplinas, entregables, horas y coste estimados, cartera y PDF de una página |
| `bcf` | Incidencias BCF 2.1, una por cambio, con la disciplina en `Labels` y una cámara que mira a la pieza |
| `revision` | `delta_revision`, `comparar` y `guardar_delta` |

### Comandos

Sobre ficheros, sin almacén. `A.json` y `B.json` son `EquipmentModel` o el JSON definitivo del contrato (capa B); si
al lado hay `<nombre>.lecturas.json` (capa A), se usa para la trazabilidad.

| Comando | Qué hace |
|---|---|
| `python -m vellum revision diff A.json B.json [--json]` | Diff semántico: cambios por causa raíz, pendientes y administrativos |
| `python -m vellum revision ifcdiff VIEJO.ifc NUEVO.ifc [--json] [--check] [--filter F] [--relationships …] [--with-traceability] [--ignore-pset PSET]` | IFC↔IFC con IfcDiff. `--check` sale con 1 si hay diferencias |
| `python -m vellum revision summary A.json B.json [--pdf F]` | Resumen ejecutivo: disciplinas, horas y coste |

`ifcdiff` necesita el extra `delta` (`pip install -e '.[delta]'`). El BCF necesita la geometría del motor IFC: sale
con el IFC, en el tramo IFC o con `python -m vellum ficheros compilar … --anterior` ([CLI de ficheros](../ficheros.md)).

## Datum

El asistente de la web. Responde sobre los planos con el valor exacto de `extracted_fields` y su evidencia (página y
recuadro), y cambia datos de un equipo como versión nueva del JSON, solo cuando el usuario pulsa «Aplicar».

### Herramientas y guías

| Grupo | Herramientas | Escribe |
|---|---|---|
| Consulta (`consulta/`) | `consultar_campo`, `buscar_boquilla_por_servicio`, `buscar_en_documento`, `ver_evidencia`, `listar_conceptos` | No |
| Modificaciones (`modificaciones/`) | `ver_versiones`, `planificar_modificacion`, `aplicar_modificacion` | Solo `aplicar_modificacion` |
| Adjuntos (`adjuntos`) | `planificar_alta_documento`, `registrar_documento` | Solo `registrar_documento` |
| Documentos (`html`) | `crear_html` | No |
| Guías | `load_skill`, `search_skills` | No |

Consulta: del texto del ingeniero al campo. TAG, revisión y marca por coincidencia exacta; el dato, por un diccionario
cerrado de conceptos. Si el valor no está en el JSON, busca en las tablas y el texto del documento de origen. Un
equipo sin `extracted_fields` responde `SIN_DATOS`.

Las guías (skills) son Markdown en `datum/guias/`:

| Guía | Entra |
|---|---|
| `ficha_equipo` | Sola, si la web tiene un plano abierto |
| `documentos` | Sola, con un PDF adjunto |
| `boquillas`, `evidencia`, `modificaciones` | Con su herramienta, o si el modelo la pide (`load_skill`) |
| `comparar_revisiones` | Si el modelo la pide |

El catálogo vive en la tabla `datum_tools`. El código es la fuente: `python -m vellum datum publicar` añade lo nuevo,
actualiza lo que cambió y desactiva lo que ya no está. Cada turno lee lo activo de la tabla. Una herramienta que
escribe no corre sin su guía delante. Para quitar una herramienta sin desplegar: `enabled = false` en su fila
(`publicar` no la reactiva). Para dejar Datum en solo lectura: `enabled = false` en `aplicar_modificacion` y
`registrar_documento`.

### Módulos (`datum/`)

| Módulo | Qué hace |
|---|---|
| `consulta/` | Del texto al campo y su evidencia; las 5 herramientas de consulta |
| `modificaciones/` | `planificador` (instrucción → plan, determinista), `aplicador` (plan → versión que cumple el contrato), `versiones` (árbol, guardar y quién puede) y sus 3 herramientas |
| `adjuntos` | PDF adjuntos al chat y su alta como plano o revisión |
| `html` | `crear_html`: un informe HTML para descargar |
| `guias/` | Las guías en Markdown |
| `catalogo` | `datum_tools`: publicar, leer y ejecutar |
| `modelo` | Una vuelta en streaming por `core.ia` (API de Anthropic o AI Gateway de Vercel) |
| `bucle` | Un turno: herramientas en paralelo, guías, coste y tope de contexto |
| `sesiones` | `datum_sessions`: cada conversación es de su usuario |
| `turno` | Un turno de principio a fin; lo usan la CLI y la API |

### Cómo responde

- **Herramientas en paralelo.** Todas las de una vuelta a la vez. El modelo ve como mucho 12 000 caracteres de cada
  resultado.
- **El historial solo crece.** No se poda ni se resume: los modelos 5.5 ligan su razonamiento a la conversación. Si
  una conversación pasa del tope de contexto (`VELLUM_DATUM_LIMITE_CONTEXTO`), el turno no se envía y se pide
  empezar otra.
- **Razonamiento a la vista.** La web enseña el resumen del razonamiento de cada vuelta (`display: "summarized"`).
  Lo escribe la API del modelo y puede llegar en inglés aunque el prompt pida español.
- **Coste estimado.** Cada respuesta lleva tokens y coste en USD, calculado con la tarifa de lista de `datum/modelo.py`
  (el proveedor no lo devuelve). Un modelo que no está en esa tabla se estima con la tarifa más cara.

### Cómo se modifica un equipo

1. `planificar_modificacion` calcula la versión nueva sobre la de base (la cabeza de la rama más reciente, o la que
   se pida) sin escribir nada y la enseña con un `plan_id`. Sale la tarjeta «Aplicar» (evento `permiso`).
2. El usuario pulsa «Aplicar» (en la CLI, `--permitir`). El botón vale una vez y solo para ese plan; decirlo con
   palabras no basta.
3. `aplicar_modificacion` recalcula el plan sobre la misma base, que es inmutable. Si no salen los mismos cambios, no
   guarda. El usuario tiene que poder escribir en algún plano del equipo: ADMIN, dueño o miembro con WRITE (la regla
   de `sec.puede_escribir_plan`).
4. Se guarda la fila de `modified_extractions` y la versión 0 pasa a MODIFIED. Esa fila despierta al worker, que
   compila el IFC y rellena `extracted_fields` ([orquestador](../orquestador.md#worker)); a mano,
   `python -m vellum ifc run`. Hasta entonces la consulta da los valores de antes.

Las versiones forman un árbol: cada modificación sale de otra o de la versión 0, y dos ingenieros sobre la misma base
abren dos ramas. Nunca se sobrescribe. Los planes no viven en memoria del proceso: quedan en la conversación y se
recalculan al aplicar, así que sobreviven a reinicios y a varios procesos.

Cada versión se valida con `capas.validate_model` y se firma con `capas.model_sha256` (lo que recalcula el motor IFC)
antes de guardarla. El aplicador escribe lo que haría la fase 03:

- Un parámetro cambiado lleva solo lo que admite el esquema (`u` y `raw` solo en los datos de diseño; temperatura en
  `degC`).
- Una boquilla nueva sale completa: `kind`, montaje, medidas de norma de `core.normas`, lo no dicho como DEFAULT con
  el aviso DEFAULT_USED, y en su sitio del orden D8.
- Cambiar tamaño, clase o schedule de una boquilla recalcula DN, cuello y brida si son de norma; lo leído del plano no
  se toca.
- Borrar una boquilla quita sus avisos; el valor del ingeniero quita el DATA_ALERT de su parámetro.

`modified_extractions.chatbot_model` guarda el modelo que propuso el cambio y `chatbot_session_id` la conversación.

### Adjuntos y `crear_html`

Un PDF adjunto en el chat (hasta 5 por mensaje y 50 MB cada uno) entra en el turno como
`[Adjunto] «nombre» · adjunto_id=…` y trae la guía `documentos`.

1. La web pide sitio (`POST /api/chat/adjuntos`). La API guarda `meta.json` en el bucket privado `datum`
   (`<user_id>/<adjunto_id>/`) y devuelve una URL firmada. El navegador sube el PDF directo a Storage, con su SHA-256,
   páginas y el texto del principio (pdf.js).
2. El modelo saca el TAG y el tipo del nombre (`GAD_<TAG>_revN`…) o del texto. `planificar_alta_documento` decide
   revisión siguiente (si hay un plano vigente de ese equipo y tipo) o plano nuevo, y se lo pregunta a la Edge
   Function `documents-upload` (`accion: plan`) con el JWT del usuario. La lógica de planos y los permisos son los de
   «Subir revisión» y «Subir plano» de la web.
3. Tras «Registrar», `registrar_documento` hace `subir` → Storage → `confirmar`. Si la ruta ya no es la planificada
   (entró otra revisión entre medias), no escribe nada.

`crear_html` recibe el HTML en la propia llamada (hasta 120 000 caracteres). La web lo enseña con «Descargar» y vista
previa aislada, y queda con la conversación; no se escribe en ningún bucket.

### Modelos

Datum se usa con tres familias, elegibles por conversación desde el selector de la web (o `--modelo` en la CLI):

| Familia | Para qué |
|---|---|
| `sonnet` | **Recomendado por defecto**: consultas técnicas del día a día |
| `haiku` | Búsquedas puntuales de valores |
| `opus` | Modificaciones del modelo y comparativas entre revisiones |

Recomendación: `VELLUM_DATUM_MODELO=sonnet`. Sin la variable, el código usa `haiku`. En las pruebas del proyecto solo
se ha usado Haiku.

Datum es la única parte de Vellum que gasta en modelos de forma recurrente: cada pregunta es una llamada. Pon un
presupuesto o límite de gasto en la cuenta del proveedor (Anthropic o AI Gateway). Guía completa:
[modelos](../modelos.md).

### La API para la web (`api/`)

| Ruta | Qué hace |
|---|---|
| `POST /api/chat` | Un turno en streaming (SSE) |
| `GET /api/chat/modelos` | Las familias que se pueden elegir y la de por defecto |
| `GET /api/chat/tools` | El catálogo activo de `datum_tools` |
| `GET /api/chat/sesiones` | Las 50 últimas conversaciones del usuario |
| `GET /api/chat/sesiones/{id}` | Una conversación con su transcripción |
| `POST /api/chat/adjuntos` | Sitio para un PDF adjunto: su id y la subida firmada |
| `DELETE /api/chat/adjuntos/{id}` | Quita un adjunto que no se llegó a enviar |
| `GET /api/salud` | Comprobación del despliegue, sin sesión |

Eventos del SSE (`data: {json}`): `session`, `skill`, `step`, `thinking_start`, `thinking`, `text`, `tool_input`,
`tool`, `tool_result`, `evidence`, `permiso`, `done` (tokens, coste y contexto) y `error`. Cada 15 s sin eventos va un
comentario `: latido`. Si la web corta el stream (Esc), el turno se cancela. Es el contrato de
`apps/web/src/chat/sse.ts`.

- **Quién llama.** El JWT de Supabase del usuario (`Authorization: Bearer`), validado por el propio Supabase Auth
  (`/auth/v1/user`) y recordado un minuto. Sin token, 401; si Auth no contesta, 503.
- **Lecturas como el usuario.** `core.almacen.AlmacenUsuario` lee con `role = authenticated` y sus claims, como
  PostgREST: con RLS, Datum solo habla de los planos que el usuario ve. Lo que se guarda (su conversación, la versión
  nueva tras «Aplicar», el alta tras «Registrar») va con la clave secreta.
- **Varios procesos.** Cada petición abre y cierra sus conexiones. Añadir mensajes a una conversación es un solo
  `UPDATE … messages || …`: dos procesos no se pisan.
- **Adjuntos sin pasar por la API.** El PDF va del navegador a Storage con la URL firmada; la API no recibe cuerpos
  grandes (Vercel los corta a 4,5 MB).
- **CORS.** Acepta `http://localhost:5173` y los orígenes de `VELLUM_DATUM_ORIGENES`.

### Tablas y almacenamiento

| Objeto | Migración | Acceso |
|---|---|---|
| `datum_tools` | `20261129120000_datum` | Herramientas y guías. La web lee las activas |
| `datum_sessions` | `20261129120000_datum` | Conversaciones. Cada usuario lee solo las suyas; escribe la API |
| Bucket `datum` | `20261129160000_datum_adjuntos` | PDF adjuntos pendientes de registrar. Privado, sin políticas: solo la API |

### Comandos

`--almacen supabase | local | local:<carpeta>` va antes de la orden (por defecto `VELLUM_ALMACEN` o `supabase`).

| Comando | Qué hace |
|---|---|
| `python -m vellum datum publicar [--ver]` | Lleva el catálogo del código a `datum_tools`. `--ver`: enseña qué cambiaría sin escribir |
| `python -m vellum datum catalogo` | Herramientas y guías activas en la tabla |
| `python -m vellum datum preguntar "…" [--tag T] [--rev N] [--modelo haiku\|sonnet\|opus] [--email E] [--sesion ID] [--permitir PLAN]` | Un turno en la terminal. Llama al modelo |
| `python -m vellum datum servir [--host H] [--puerto P]` | La API con uvicorn (por defecto `127.0.0.1:8000`) |

En `preguntar`: `--tag` y `--rev` simulan el plano abierto en la web; con `--email` (un usuario de `app_users`) la
conversación se guarda; `--sesion` la continúa (necesita `--email`); `--permitir` es el botón «Aplicar» de ese plan.

```bash
python -m vellum datum preguntar "presión de diseño de 30V07 rev 2"
python -m vellum datum preguntar "sube la N1 200 mm" --email ana@empresa.com                  # sale el plan-…
python -m vellum datum preguntar "adelante" --email ana@empresa.com --sesion ID --permitir plan-…
```

### Configuración

| Variable | Defecto | Para qué |
|---|---|---|
| `DATABASE_URL` | — | Postgres de tu proyecto de Supabase |
| `SUPABASE_URL` | — | Tu proyecto: Auth, Storage y la Edge Function `documents-upload` |
| `SUPABASE_SECRET_KEY` | — | Escrituras de la API (también vale `SUPABASE_SERVICE_ROLE_KEY`) |
| `SUPABASE_PUBLISHABLE_KEY` | — | Validar el JWT y llamar a `documents-upload` (también `SUPABASE_ANON_KEY`) |
| `ANTHROPIC_API_KEY` | — | Llamadas directas a la API de Anthropic. Tiene prioridad |
| `VERCEL_AI_GATEWAY` | — | Llamadas por el AI Gateway de Vercel, si no hay `ANTHROPIC_API_KEY` (también `AI_GATEWAY_API_KEY`) |
| `VELLUM_DATUM_MODELO` | `haiku` | Familia por defecto. Recomendado: `sonnet` |
| `VELLUM_DATUM_ESFUERZO` | `medium` | Esfuerzo de razonamiento: `low` · `medium` · `high` |
| `VELLUM_DATUM_MAX_TOKENS` | `32000` | Tope de salida de una vuelta, razonamiento incluido |
| `VELLUM_DATUM_MAX_VUELTAS` | `12` | Vueltas del modelo por turno |
| `VELLUM_DATUM_LIMITE_CONTEXTO` | `800000` | Tokens de una conversación a partir de los cuales no se envía otro turno |
| `VELLUM_DATUM_ORIGENES` | — | URL de tu web (varias, separadas por comas). Sin ella, la API solo acepta `localhost:5173` |
| `VELLUM_CACHE_DIR` | `~/.cache/vellum` | Caché local. En Vercel, `/tmp/vellum` |
| `VELLUM_LLM_HAIKU`, `VELLUM_LLM_SONNET`, `VELLUM_LLM_OPUS` | — | Cambian el modelo que toca a cada familia (p. ej. `VELLUM_LLM_OPUS=haiku`) |

En la web, `VITE_DATUM_API_URL` con la URL de la API. Sin ella, el chat se abre y avisa.

### Despliegue

Antes: las migraciones `20261129120000_datum` y `20261129160000_datum_adjuntos` aplicadas en tu proyecto de Supabase y
la Edge Function `documents-upload` desplegada (para los adjuntos).

**En cualquier servidor con Python:**

```bash
pip install -e '.[almacen,datum]'
python -m vellum datum servir --host 0.0.0.0 --puerto 8000
```

Con las variables de arriba en el entorno o en `.env`, detrás de un proxy con HTTPS.

**En Vercel:** `apps/datum-api/desplegar.sh [carpeta]` monta solo `core` y `fase06_revision/{api,datum}` (sin
ifcopenshell ni numpy) y lo despliega en producción en tu cuenta.

| Variable del script | Para qué |
|---|---|
| `VERCEL_TOKEN` | Token de tu cuenta de Vercel (del entorno o del `.env` de la raíz) |
| `VERCEL_SCOPE` | Equipo de Vercel, si el proyecto va en uno; vacío, la cuenta personal del token |
| `VELLUM_DATUM_PROYECTO` | Nombre del proyecto en Vercel (`vellum-datum`) |

La región va en `apps/datum-api/vercel.json`: ponla junto a la de tu proyecto de Supabase. Las variables del proyecto
(las de [Configuración](#configuración), con `VELLUM_CACHE_DIR=/tmp/vellum`) se ponen una vez con `vercel env add`.

**Después, en los dos casos:**

1. `VELLUM_DATUM_ORIGENES` con la URL de tu web.
2. `python -m vellum datum publicar` contra tu proyecto: carga las herramientas y guías en `datum_tools`.
3. `VITE_DATUM_API_URL` en la web con la URL de la API, y volver a compilarla.
4. `GET /api/salud` responde `{"ok": true, "servicio": "datum"}`.
5. Presupuesto o límite de gasto en la cuenta del proveedor de modelos.

## Pruebas

`tests/fase06_revision/`: delta (semántica, IFC↔IFC, impacto, BCF, CLI) y Datum (consulta, modificaciones,
adjuntos, chat y API con un modelo falso; tablas y almacenes en Postgres).

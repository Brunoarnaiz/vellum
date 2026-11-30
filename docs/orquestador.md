# Orquestador

Encadena las fases, que no se importan entre sí: lo que una necesita de otra se lo pasa el orquestador.

Código: `src/vellum/core/orquestador/`.

| Pieza | Carpeta | Comando | Qué hace |
|---|---|---|---|
| Tramo IFC | `ifc/` | `python -m vellum ifc …` | Del JSON definitivo a `ifc_models`: compilar, validar, comparar y publicar |
| Worker | `worker/` | `python -m vellum worker …` | La cola `ops.jobs`: del PDF subido al IFC publicado, sin pasos a mano |
| CLI de ficheros | `ficheros/` | `python -m vellum ficheros …` | Lo mismo sobre ficheros en disco, sin almacén ([ficheros](ficheros.md)) |

`ifc` y `worker` aceptan `--almacen supabase | local | local:<carpeta>` antes de la orden (por defecto
`VELLUM_ALMACEN` o `supabase`).

## Tramo IFC

Del JSON definitivo (fase 03, o una modificación de Datum) al IFC validado y publicado.

| | |
|---|---|
| Entra | Versiones del JSON: `validated_extractions` (no SUPERSEDED ni REJECTED) y sus `modified_extractions`; el IFC de referencia del equipo si está en `documents` |
| Sale | `extracted_fields`, `ifc_artifacts`, `ifc_inspections`, `reference_comparisons`, `revision_diffs`, los ficheros en los buckets `ifc` y `reports`, y `ifc_models` (lo publicado) |

### Una pasada

`python -m vellum ifc run` (`vellum.core.orquestador.ifc.ejecutar`):

1. `extracted_fields` de las versiones que no lo tengan (fase 04).
2. Las órdenes pendientes. Una orden = una versión del JSON × versión del motor × esquema IFC. Pendiente = sin
   artefacto **validado** de este motor, comparado (G11) con la referencia que el equipo tiene ahora: si llega un IFC
   de referencia nuevo, se vuelve a validar. Van por equipo y, dentro de cada uno, de la revisión más baja a la más
   alta: la delta de cada revisión necesita la anterior ya compilada.
3. Cada orden (`procesar`, en `ifc/proceso.py`):
   1. revisión anterior: la última compilación terminada (con su validación guardada, de cualquier estado o motor) de
      la revisión más alta por debajo, del mismo TAG y esquema;
   2. compilar (fase 04) con los validadores y reglas de la fase 03 y el delta de la fase 06;
   3. G08–G11 (fase 05), con el IFC de referencia del equipo si lo hay;
   4. con revisión anterior: IFC de cambios (fase 04) y `comparar` (fase 06): resumen, IFC↔IFC, BCF y `revision_diffs`;
   5. guardar compilación, validación y delta, en ese orden. Hasta que se guarda la validación, la versión sigue
      pendiente.
4. Refrescar la publicación de todos los equipos y revisiones (fase 05): publica la compilación vigente que pasó los
   controles y retira la de las versiones invalidadas o sustituidas.

### Garantías

- **Cada orden fija su `json_sha256`.** Si el JSON leído ya no es el de la orden, no se compila (`HASH_MISMATCH`). Dos
  cambios sobre la misma base son dos versiones y dos IFC; un cambio a mitad de compilación no entra en ese IFC.
- **Determinista.** El `artifact_id` sale de la versión del JSON, el esquema, la versión del motor y la revisión
  anterior. La versión del motor es `vellum.__version__` más una huella de todo el código que cambia el IFC: si cambia
  ese código (o se pasa `--label`), la siguiente pasada recompila todo.
- **Un fallo no para a las demás.** La versión fallida sigue pendiente y se reintenta en la siguiente pasada.

| Error | Cuándo | ¿Reintentable? |
|---|---|---|
| `NOT_FOUND`, `HASH_MISMATCH`, `INVALID_JSON` | Al leer la versión | No |
| `IFC_INVALID` | Al compilar, validar o comparar | No (el motor es determinista) |
| `TRANSIENT` | Al guardar | Sí |

`ifc run` calcula las órdenes al vuelo y no reserva nada: es una pasada a mano. Para reservas, reintentos programados
y varios procesos a la vez está el [worker](#worker).

### Comandos

`--tag` se puede repetir. `--schema` es `IFC4` (por defecto) o `IFC4X3`.

| Comando | Qué hace |
|---|---|
| `python -m vellum ifc version [--label L] [--schema S]` | Versión del motor |
| `python -m vellum ifc ordenes [--tag T] [--all] [--label L] [--schema S]` | Qué se compilaría. `--all`: también lo ya compilado por este motor |
| `python -m vellum ifc run [--tag T] [--json-id ID] [--limit N] [--all] [--label L] [--schema S] [--sin-campos] [--sin-publicar] [--json]` | Una pasada |
| `python -m vellum ifc status [--tag T]` | Versiones, pendientes, compilaciones por estado y lo publicado |
| `python -m vellum ifc publicar` | Refresca `ifc_models` sin compilar |

En `run`: `--json-id` compila solo esa versión (validada o modificación), `--limit` pone un tope de órdenes,
`--sin-campos` no rellena `extracted_fields`, `--sin-publicar` no refresca `ifc_models` y `--json` da el resumen en
JSON.

## Worker

Lleva un plano subido desde la web (o registrado con `python -m vellum ingesta register`) hasta su IFC publicado, sin
pasos a mano. Código: `vellum.core.orquestador.worker`.

**El worker no llama a ningún modelo de lenguaje**: sin visión en las tablas, sin LLM en la clasificación y sin juez
en la inferencia. Esas opciones siguen en los comandos de cada fase. El único servicio externo opcional es el OCR de
Azure Document Intelligence (`--ocr azure`, o `auto` con `AZURE_DI_ENDPOINT` y `AZURE_DI_KEY`); por defecto, Tesseract
en local.

### Etapas

| Etapa | Unidad | Pendiente | Qué ejecuta |
|---|---|---|---|
| PREPROCESS | equipo (TAG) | PDF en `UPLOADED`, `MEASURED` o `FAILED` | `ingesta preprocess --tag` (fase 01) |
| CLASSIFY | equipo (TAG) | documentos preprocesados sin `doc_type` | `ingesta classify --tag` (fase 01, solo reglas) |
| EXTRACT | equipo y revisión del GA | órdenes de la fase 02 sin extracción | la orden de la fase 02 (mismo `job_id` que `extractions.job_id`) |
| INFER | extracción vigente | sin JSON definitivo abierto | `run_extraction` (fase 03, sin juez) |
| IFC | versión del JSON | sin artefacto validado de este motor | `procesar` del [tramo IFC](#tramo-ifc) y refresco de `ifc_models` de ese equipo y revisión |

Cada etapa usa el «pendiente» de su fase: el worker no decide qué hay que hacer, solo lo encola, lo reparte y lo
reintenta. Las CLI de las fases funcionan igual sin él. Un equipo que la clasificación deja en `NEEDS_REVIEW` sin
perfil espera a `python -m vellum ingesta review`; al revisarlo, el aviso de `equipment` lo pone en marcha.

### La cola: `ops.jobs`

Migración `supabase/migrations/20261129200000_ops.sql`. Una fila por orden y etapa; `ops.job_attempts` guarda cada
intento. El `job_id` sale de la huella de las entradas: la misma orden no se encola dos veces, y unas entradas nuevas
(otro documento, otra versión del extractor o del motor, otra referencia IFC) dan una orden nueva.

- **Reserva.** La siguiente orden lista por etapa (PREPROCESS antes que IFC), prioridad, revisión y antigüedad, con una
  reserva de 15 min que el worker renueva cada minuto. Dos órdenes del mismo equipo (`lock_key` = TAG) nunca corren a
  la vez: las revisiones se compilan en orden y la delta de cada una sale contra la anterior. Se pueden levantar
  varios workers.
- **Antes de ejecutar** se comprueba que la orden sigue pendiente. Si otro (la CLI de la fase, otro worker) ya la
  hizo, queda `CANCELLED`.
- **Fallos.** `RETRY_WAIT` con espera de 30 s × 4^(intento − 1), hasta 3 intentos; después, `DEAD_LETTER`. Los
  fallos del motor IFC que no son `TRANSIENT` van directos a `DEAD_LETTER`. Si el worker muere, la reserva caduca y
  otro la retoma; si caduca en todos los intentos (p. ej. por falta de memoria), `DEAD_LETTER` con `LEASE_EXPIRED`.
  Una orden en `DEAD_LETTER` no vuelve sola: `worker reintentar`.
- **Disparo.** `documents`, `equipment`, `extractions`, `validated_extractions` y `modified_extractions` avisan con
  `NOTIFY vellum_worker` (trigger por sentencia). El worker escucha y planifica en el momento; sin avisos (pooler en
  modo transacción) planifica cada 30 s. Así una subida de la web, una revisión de la clasificación o un «Aplicar» de
  Datum se procesan solos.
- **Acceso.** Solo el worker y `service_role` ven el esquema `ops`; la web no tiene permiso.

Estados: `PENDING`, `RUNNING`, `RETRY_WAIT`, `SUCCEEDED`, `CANCELLED`, `DEAD_LETTER`.

### Una pasada

Planificar todas las etapas → reservar y ejecutar hasta vaciar la cola → volver a planificar mientras haya salido
trabajo. Un PDF recién subido recorre las cinco etapas en la misma pasada. La salida de cada fase (sus últimos
4 000 caracteres) se guarda en el resultado o en el error de la orden. Con `SIGTERM` o `SIGINT` termina la orden en
curso y sale.

### Comandos

| Comando | Qué hace |
|---|---|
| `python -m vellum worker run [--una-vez] [--etapas E …] [--ocr tesseract\|auto\|azure\|none] [--procesos N] [--sin-recortes] [--schema S] [--intervalo S] [--lease S] [--max-intentos N]` | El worker en marcha (o una pasada con `--una-vez`) |
| `python -m vellum worker planificar [--etapas E …]` | Encola lo pendiente y enseña la cola, sin ejecutar |
| `python -m vellum worker estado [--fallidos N]` | Órdenes por etapa y estado, y las últimas que fallaron con su error |
| `python -m vellum worker reintentar [--job ID …] [--etapa E] [--tambien-hechas]` | `DEAD_LETTER` (o también `SUCCEEDED` y `CANCELLED`) → `PENDING` |

`--nombre N` va antes de la orden: quién reserva (por defecto, máquina-pid). Con `--almacen local` la cola va en
memoria y `run` hace una sola pasada (para probar sin Supabase).

### Configuración

| Variable | Defecto | Para qué |
|---|---|---|
| `DATABASE_URL` | — | Postgres de tu proyecto de Supabase. Pooler en modo sesión o conexión directa: en modo transacción no llegan los avisos |
| `SUPABASE_URL`, `SUPABASE_SECRET_KEY` | — | Storage: bajar los PDF y subir páginas, JSON e IFC |
| `VELLUM_WORKER_ETAPAS` | todas | Solo algunas etapas, separadas por comas (`--etapas`) |
| `VELLUM_WORKER_OCR` | `tesseract` | Motor de OCR del preprocesado (`--ocr`) |
| `VELLUM_WORKER_PROCESOS` | `2` | Procesos del preprocesado (`--procesos`) |
| `VELLUM_WORKER_INTERVALO` | `30` | Segundos entre planificaciones sin avisos (`--intervalo`) |
| `VELLUM_WORKER_NOMBRE` | máquina-pid | Quién reserva las órdenes (`--nombre`) |

Por flag: `--lease` (900 s), `--max-intentos` (3), `--schema` (`IFC4`), `--sin-recortes` (sin recortes a 300 ppp).
El worker no necesita claves de modelos ni puertos abiertos.

### Despliegue

Imagen Docker, variables y dónde correrlo: [`infra/`](../infra/README.md). Antes del primer arranque, la migración
`20261129200000_ops` tiene que estar aplicada en tu proyecto de Supabase.

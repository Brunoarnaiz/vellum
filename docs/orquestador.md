# Orquestador

Encadena las fases, que no se importan entre sí: lo que una necesita de otra se lo pasa el orquestador. Código:
`src/vellum/core/orquestador/`. Tiene el **tramo IFC** (del JSON definitivo a `ifc_models`), el **worker** (la cola
`ops.jobs` y todas las fases encadenadas, del PDF subido al IFC publicado) y la CLI sobre ficheros
([`ficheros.md`](ficheros.md)).

## Tramo IFC: del JSON definitivo a `ifc_models`

`vellum.core.orquestador.ifc` y `python -m vellum ifc …`. Viene de `ga2model/ifc_jobs.py`,
`ga2model/ifc/queue_worker.py` y el notebook `databricks/notebooks/11_12_ifc_pipeline.py` de hack-tc03.

Una pasada (`ejecutar`, `python -m vellum ifc run`):

1. `extracted_fields` de las versiones que no lo tengan (fase 04).
2. Las órdenes pendientes: una por versión del JSON (`validated_extractions` no SUPERSEDED ni REJECTED y sus
   `modified_extractions`), versión del motor y esquema IFC. Pendiente = sin artefacto **validado** de este motor
   comparado (G11) con la referencia que el equipo tiene ahora: si llega un IFC de referencia nuevo, se vuelve a validar.
   Van por equipo y, dentro de cada uno, de la revisión más baja a la más alta.
3. Cada orden (`procesar`):
   1. revisión anterior: la última compilación de la revisión más alta por debajo, del mismo TAG y esquema;
   2. compilar (fase 04) con los validadores y reglas de la fase 03 y el delta de la fase 06;
   3. G08–G11 (fase 05), con el IFC de referencia del equipo si está en `documents`;
   4. con revisión anterior: IFC de cambios (fase 04) y `comparar` (fase 06): resumen, IFC↔IFC, BCF, `revision_diffs`;
   5. guardar compilación, validación y delta, en ese orden.
4. Refrescar la publicación de todos los equipos y revisiones (fase 05): publica la compilación vigente que pasó los
   controles y retira la de las versiones invalidadas.

Cada orden fija su `json_sha256`: si el JSON cambió desde que se calculó, no se compila (`HASH_MISMATCH`). Dos cambios
sobre la misma base son dos versiones y dos IFC; un cambio a mitad de compilación no entra en ese IFC. Un fallo
(`NOT_FOUND`, `HASH_MISMATCH`, `INVALID_JSON`, `IFC_INVALID` o `TRANSIENT` al guardar) no para a las demás y la versión
sigue pendiente.

| Comando | Qué hace |
|---|---|
| `python -m vellum ifc version [--label L]` | Versión del motor: `vellum.__version__` + huella de todo el código que cambia el IFC |
| `python -m vellum ifc ordenes [--tag T] [--all]` | Qué se compilaría |
| `python -m vellum ifc run [--tag T] [--json-id ID] [--limit N] [--all] [--label L] [--schema IFC4X3]` | Una pasada |
| `python -m vellum ifc status [--tag T]` | Versiones, pendientes, compilaciones por estado y lo publicado |
| `python -m vellum ifc publicar` | Refresca `ifc_models` sin compilar |

Si cambia el código del motor (o se pasa `--label`), cambia su versión y la siguiente pasada recompila todo.

### Diferencias con hack-tc03

- Sin cola: las órdenes se calculan al vuelo con la misma huella e `ifc_job_id` que `ops.ifc_jobs`. No hay reservas
  entre procesos ni reintentos programados; una versión fallida se reintenta en la siguiente pasada.
- La revisión anterior sale de `ifc_artifacts` (compilaciones validadas), no de las órdenes SUCCEEDED.
- Los resultados de G08–G11 van a `ifc_artifacts`, `ifc_inspections` y `reference_comparisons`; no a
  `ops.execution_gates`.
- Verificado contra el original: mismas salidas del delta en 12 pares de revisiones (ver la fase 06).

`python -m vellum ifc run` sigue sin cola (una pasada a mano); la cola, las reservas y los reintentos son del worker.

## Worker

`vellum.core.orquestador.worker` y `python -m vellum worker …`. Lleva un plano subido desde la web (o registrado con
`ingesta register`) hasta su IFC publicado, sin pasos a mano. Viene de `ga2model/ifc_jobs.py`,
`ga2model/ifc/queue_worker.py` y los Jobs de Databricks que encadenaban los notebooks de hack-tc03. Imagen y
despliegue: [`infra/`](../infra/README.md).

### Etapas

| Etapa | Unidad | Pendiente | Qué ejecuta |
|---|---|---|---|
| PREPROCESS | equipo (TAG) | PDF en `UPLOADED`, `MEASURED` o `FAILED` | `ingesta preprocess --tag` (fase 01) |
| CLASSIFY | equipo (TAG) | documentos preprocesados sin `doc_type` | `ingesta classify --tag` (fase 01, solo reglas) |
| EXTRACT | equipo y revisión del GA | órdenes de la fase 02 sin extracción | la orden de la fase 02 (mismo `job_id` que `extractions.job_id`) |
| INFER | extracción vigente | sin JSON definitivo abierto | `run_extraction` (fase 03, sin juez) |
| IFC | versión del JSON | sin artefacto validado de este motor | `procesar` del tramo IFC y refresco de `ifc_models` de ese equipo y revisión |

Cada etapa usa el «pendiente» que ya tenía su fase: el worker no decide qué hay que hacer, solo lo encola, lo reparte
y lo reintenta. Ninguna etapa llama a modelos de pago (sin visión, sin LLM en la clasificación y sin juez): para eso
siguen los comandos de cada fase. Un equipo que la clasificación deja en `NEEDS_REVIEW` sin perfil espera a
`ingesta review`; al revisarlo, el aviso de `equipment` lo pone en marcha.

### La cola: `ops.jobs`

Migración `supabase/migrations/20261129200000_ops.sql`. Una fila por orden y etapa, con `job_id` sacado de la huella
de sus entradas: la misma orden no se encola dos veces y unas entradas nuevas (otro documento, otra versión del
extractor o del motor, otra referencia IFC) dan una orden nueva. `ops.job_attempts` guarda cada intento.

- **Reserva**: la siguiente orden lista por etapa (PREPROCESS antes que IFC), prioridad y revisión, con lease de 15 min
  que el worker renueva cada minuto. Dos órdenes del mismo equipo (`lock_key` = TAG) nunca corren a la vez: las
  revisiones se compilan en orden y la delta de cada una sale contra la anterior. Se pueden levantar varios workers.
- **Antes de ejecutar** se vuelve a comprobar que la orden sigue pendiente; si otro (la CLI de la fase, otro worker)
  ya la hizo, queda `CANCELLED`.
- **Fallos**: `RETRY_WAIT` con espera de 30 s × 4^(intento − 1) hasta 3 intentos y después `DEAD_LETTER`. Los fallos
  del motor IFC que no son de red (`HASH_MISMATCH`, `INVALID_JSON`, `IFC_INVALID`…) van directos a `DEAD_LETTER`: el
  motor es determinista. Si el worker muere, la reserva caduca y otro la retoma; si muere en los tres intentos
  (p. ej. sin memoria), `DEAD_LETTER` con `LEASE_EXPIRED`. Una orden en `DEAD_LETTER` no vuelve sola: `worker
  reintentar`.
- **Disparo**: `documents`, `equipment`, `extractions`, `validated_extractions` y `modified_extractions` avisan con
  `NOTIFY vellum_worker` (trigger por sentencia). El worker escucha y planifica en el momento; sin avisos (pooler en
  modo transacción) planifica cada 30 s. Así una subida de la web, una revisión de la clasificación o un «Aplicar» de
  Datum se procesan solos.
- Solo el worker y `service_role` ven `ops`: la web no tiene permiso sobre el esquema.

### Una pasada

`planificar` (todas las etapas) → reservar y ejecutar hasta vaciar la cola → volver a planificar mientras haya salido
trabajo. Un PDF recién subido recorre las cinco etapas en la misma pasada. La salida de cada fase se guarda (la cola)
en el resultado o en el error de la orden. Con `SIGTERM` termina la orden en curso y sale.

| Comando | Qué hace |
|---|---|
| `python -m vellum worker run [--una-vez] [--etapas …] [--ocr tesseract\|auto\|azure\|none] [--intervalo S]` | El worker en marcha (o una pasada) |
| `python -m vellum worker planificar [--etapas …]` | Encola lo pendiente y enseña la cola, sin ejecutar |
| `python -m vellum worker estado [--fallidos N]` | Órdenes por etapa y estado, y las últimas que fallaron con su error |
| `python -m vellum worker reintentar [--job ID …] [--etapa E] [--tambien-hechas]` | `DEAD_LETTER` (o también hechas y canceladas) → `PENDING` |

Con `--almacen local` la cola va en memoria y `run` hace una sola pasada (para probar sin Supabase).

### Diferencias con hack-tc03

- Una sola tabla (`ops.jobs`) en lugar de `ops.extraction_jobs`, `ops.extraction_attempts` e `ops.ifc_jobs`, y sin
  `ops.execution_gates` (G08–G11 van a `ifc_artifacts`, `ifc_inspections` y `reference_comparisons`).
- La cola no sustituye al «pendiente» de cada fase: lo encola. Las CLI de las fases siguen funcionando igual sin ella.
- Reservas serializadas con un candado de transacción (en Delta era un conflicto de concurrencia) y aviso por
  `NOTIFY` en lugar de un Job programado.

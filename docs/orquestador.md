# Orquestador

Encadena las fases, que no se importan entre sí: lo que una necesita de otra se lo pasa el orquestador. Código:
`src/vellum/core/orquestador/`. De momento está el **tramo IFC**.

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

### Pendiente

La migración `ops` (`ops.ifc_jobs`, `ops.execution_gates`) con reservas, reintentos y DEAD_LETTER, el disparo al
escribir una versión nueva y el encadenado de las fases 01 → 03.

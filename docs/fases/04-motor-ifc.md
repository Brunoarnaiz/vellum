# Fase 04 · Motor IFC

JSON definitivo → IFC4 en borrador, con su informe de faults, el mapa de componentes y `extracted_fields`.

Código: `src/vellum/fase04_motor_ifc/`. Determinista, sin IA: la misma entrada, con la misma versión del motor y la
misma fecha de compilación, da el mismo IFC byte a byte.

## Qué entra y qué sale

| | |
|---|---|
| Entra | Una versión del JSON definitivo: `validated_extractions` (VALIDATED, la de la inferencia) o `modified_extractions` (MODIFIED, cada versión que guarda un ingeniero), con su `json_sha256`. Las etiquetas del equipo (`equipment`) y la plantilla IFC de su perfil (`processing_profiles`) |
| Sale | El IFC en el bucket `ifc` (`<json_id>/<artifact_id>/model.ifc`), su fila en `ifc_artifacts` en **DRAFT** y sin G08/G09 (`schema_valid` e `ids_valid` nulos), el mapa en `ifc_component_map` y los informes en el bucket `reports`, en la misma carpeta: `equipment.json`, `faults.json`, `ifc_component_map.json` y `piping_ports.json` |
| Con revisión anterior | El delta con la revisión anterior (calculado por la [fase 06](06-revision.md)) escrito en el IFC (pset `GA2M_RevisionDiff`) y el IFC de cambios `model_diff.ifc` junto al IFC: añadido en verde, modificado en ámbar, eliminado y posición anterior en rojo fantasma |
| Además | `extracted_fields` de las versiones que aún no tienen fila (las MODIFIED; la VALIDATED la escribe la [fase 03](03-inferencia.md)) |

El IFC queda en DRAFT: los controles de la [fase 05](05-validacion-ifc.md) lo validan y deciden su estado.

## Cómo funciona

- **Lectura comprobada.** Se pide una versión por su tabla, su id y su hash. Se comprueba el hash guardado y, en la
  capa B, el recalculado sobre el JSON. Si algo no cuadra, no se compila: `NOT_FOUND`, `HASH_MISMATCH` o
  `INVALID_JSON`.
- **Enriquecimiento sin pisar.** Clase, soporte, norma y plantilla se completan desde `equipment` y
  `processing_profiles` solo donde el JSON no trae valor.
- **Geometría paramétrica.** Familias por tipo de equipo; las boquillas llevan cuello, cubo y brida ASME. Todo valor
  por defecto que pone una familia queda registrado como supuesto (`Assumption`) y sale como fault.
- **IFC trazable.** IFC4 (o IFC4X3 con `--schema`), en mm, jerarquía Proyecto → Sitio → equipo → piezas, psets
  `GA2M_*`, un puerto por boquilla en la cara de brida, materiales y traza por pieza (`GA2M_Traceability`). Cabecera
  con generador, autor y proyecto «Vellum».
- **GUID deterministas.** El GlobalId de cada elemento depende solo del TAG y de la clave estable de la pieza
  (`NOZZLE:N3`, `SHELL`…): N3 tiene el mismo GlobalId en todas las revisiones y el diff IFC↔IFC empareja por GUID. Las
  relaciones y psets derivan el suyo de los elementos que relacionan. Están en `vellum.core.contrato.guids`, que
  comparten el escritor, G08 y el delta.
- **Artefacto determinista.** `artifact_id` es un hash de la versión del JSON, su contenido, el esquema IFC, la versión
  del motor y, si hay revisión anterior, el contenido de esta. Recompilar con un motor nuevo da otro artefacto.
- **Versión del motor.** `engine_version` = `vellum.__version__` + huella de todo el código que cambia el IFC o su
  validación (`core/contrato`, `core/normas`, validadores y reglas de la fase 03, fases 04 y 05, delta de la fase 06 y
  el tramo IFC del orquestador). Cualquier cambio en ese código da otra versión y el tramo IFC recompila.

### Familias de geometría

| Módulo | Equipos |
|---|---|
| `verticales` | Recipiente vertical, columna y tanque (faldón, patas, fondo plano) |
| `horizontales` | Recipiente horizontal e intercambiador (silletas) |
| `maquinas` | Bomba y compresor, y una caja genérica de reserva |
| `boquillas` | Cuello + cubo + brida, con tamaño y clase resueltos |

Los perfiles de fondos están en `vellum.core.normas.fondos`, porque también los usan la inferencia y la física.

### Faults

`detect_faults` genera el informe de faults que se marca en el IFC y decide si el IFC puede quedar validado:

| Tipo | De dónde sale |
|---|---|
| `falta` | Campos obligatorios vacíos |
| `incorrecto` | Validadores físicos y normativos de la fase 03; geometría que no se puede construir |
| `contradictorio` | Lecturas que discrepan entre documentos |
| `inferido` | Valores de la capa de inferencia o de la familia paramétrica, nunca leídos. La severidad depende del grado |
| `ilegible` | Confianza baja o sin cita |

Una medida que da la forma del IFC (diámetro, TL-TL) inferida por estadística (grado D) o puesta por defecto es un
fault **bloqueante**: el IFC no se publica y la pregunta va al ingeniero. La herencia de lo leído en la otra revisión
no bloquea. Mejor preguntar que publicar una forma inventada.

Los validadores y las reglas de la fase 03 no se importan aquí: quien encadena las fases los ejecuta y pasa sus
resultados.

## Módulos

| Módulo | Qué hace |
|---|---|
| `entrada` | Carga la capa B o un `EquipmentModel`, comprueba el hash de la versión y la enriquece con el maestro y el perfil |
| `geometria` | Familias paramétricas y `build_assembly` (el `Assembly` esperado, que también usa G10) |
| `ifc` | Escritor IFC4/IFC4X3, psets, materiales, traza y exportación del mapa de componentes y los puertos para piping |
| `faults` | `detect_faults` |
| `compilacion` | `compilar` (sin almacén), `guardar_compilacion`, `compilar_version` (lee, compila y guarda) y `engine_version` |
| `cambios` | `escribir_ifc_cambios` (`model_diff.ifc`, con los faults ya validados por la fase 05) e `ifc_revision_anterior` (el IFC del artefacto anterior o uno escrito desde su modelo, para el IFC↔IFC de la fase 06) |
| `campos` | `rellenar`: las filas de `extracted_fields` que faltan, idempotente (nunca toca las que ya están) |

## Cómo se encadena

Ninguna fase importa de otra. El tramo IFC del [orquestador](../orquestador.md) (`vellum.core.orquestador.ifc`) pasa
los validadores de la fase 03 y el delta de la fase 06, entrega la `Compilacion` a la fase 05 y escribe el IFC de
cambios cuando la fase 05 ya validó:

```python
from vellum.fase04_motor_ifc.compilacion import compilar_version
comp = compilar_version(db, "VALIDATED", validated_extraction_id,
                        validar=validadores.validate_model,                         # fase 03
                        comprobar=lambda m: reglas.run_checks(m, include_validators=False),
                        revision_anterior=modelo_rev_anterior,                      # si la hay
                        diferenciar=delta.delta_revision)                           # fase 06
# comp.model, comp.assembly y comp.fault_report → controles de la fase 05
```

El worker ejecuta el tramo IFC al llegar cada versión nueva del JSON, con reservas y reintentos en `ops.jobs`.

## Comandos

La fase no tiene grupo propio: se ejecuta con el tramo IFC, que encadena las fases 04 a 06.

| Comando | Qué hace |
|---|---|
| `python -m vellum ifc version [--label L]` | Versión del motor |
| `python -m vellum ifc ordenes [--tag T] [--all]` | Qué versiones del JSON se compilarían |
| `python -m vellum ifc run [--tag T] [--json-id ID] [--limit N] [--all] [--label L] [--schema IFC4\|IFC4X3] [--sin-campos] [--sin-publicar] [--json]` | Rellena `extracted_fields`, compila, valida, compara y publica. `--sin-campos` no rellena `extracted_fields` |
| `python -m vellum ifc status [--tag T]` | Estado del tramo IFC |

`--label` añade una etiqueta a la versión del motor y fuerza recompilar sin cambiar código. Opción común, antes del
subcomando: `--almacen supabase | local | local:<carpeta>`.

Sobre ficheros, sin almacén: `python -m vellum ficheros ifc`, `ifc-contrato`, `compilar` y `faults` (ver
[`../ficheros.md`](../ficheros.md)).

## Configuración

No lee variables de entorno propias. El almacén se elige con `--almacen` o `VELLUM_ALMACEN` (por defecto
`supabase`); la conexión es común a todas las fases (ver el [README](../../README.md)).

## Tests

```bash
.venv/bin/python -m pytest tests/fase04_motor_ifc
```

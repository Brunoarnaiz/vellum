# Fase 04 · Motor IFC

JSON definitivo → IFC4 en borrador por un lado y `extracted_fields` por otro.

Código: `src/vellum/fase04_motor_ifc/`. Viene de `ga2model/geometry/`, `ga2model/ifc/` (escritor, GUID, carga y
compilación de `tables.py`), `ga2model/faults.py` (`detect_faults`), la comprobación de `ga2model/ifc_jobs.py` y
`rag/indice.py` de hack-tc03.

## Qué entra y qué sale

| | |
|---|---|
| Entra | Una versión del JSON definitivo: `validated_extractions` (VALIDATED) o `modified_extractions` (MODIFIED), con su `json_sha256`. Las etiquetas del equipo (`equipment`) y la plantilla de su perfil (`processing_profiles`) |
| Sale | El IFC en el bucket `ifc` (`<json_id>/<artifact_id>/model.ifc`), su fila en `ifc_artifacts` en **DRAFT** y sin G08/G09, el mapa en `ifc_component_map` y los informes en `reports` (`equipment.json`, `faults.json`, `ifc_component_map.json`, `piping_ports.json`) |
| Además | `extracted_fields` de las versiones que no tienen fila (las MODIFIED o un relleno; la VALIDATED la escribe la fase 03) |

## Módulos

| Módulo | Qué hace |
|---|---|
| `entrada` | Carga la capa B (con `core.contrato.capas.compat`) o un `EquipmentModel` 1.x, comprueba el hash de la versión (`HASH_MISMATCH`, `NOT_FOUND`, `INVALID_JSON`) y completa clase, soporte, norma y plantilla sin pisar el JSON |
| `geometria` | Familias paramétricas: vertical/columna/tanque, horizontal/intercambiador, máquinas y caja genérica; boquillas con bridas ASME. Todo valor por defecto queda como `Assumption` |
| `ifc` | Escritor IFC4/IFC4X3 con psets `GA2M_*`, puertos en la cara de brida, materiales y traza por pieza |
| `faults` | `detect_faults`: lo del propio JSON y la geometría. Los validadores y reglas de la fase 03 llegan ya ejecutados (`validacion=`, `comprobaciones=`) |
| `compilacion` | `compilar` (sin almacén), `guardar_compilacion`, `compilar_version` (lee, compila y guarda) y `engine_version` (versión + huella del código de `core/contrato`, `core/normas`, fase 04 y fase 05) |
| `campos` | `rellenar`: las filas de `extracted_fields` que faltan, con `core.contrato.capas.desglose.extracted_fields_row` |

Los GlobalId deterministas están en `vellum.core.contrato.guids`: los usan el escritor, G08 y el delta (fase 06).

## Cómo se encadena

```python
from vellum.fase04_motor_ifc.compilacion import compilar_version
comp = compilar_version(db, "VALIDATED", validated_extraction_id,
                        validar=validadores.validate_model,                         # fase 03
                        comprobar=lambda m: reglas.run_checks(m, include_validators=False))
# comp.model, comp.assembly y comp.fault_report → controles de la fase 05
```

Ninguna fase importa de otra: quien encadena (el orquestador) pasa los validadores de la fase 03 y entrega la
`Compilacion` a la fase 05.

## Diferencias con hack-tc03

- El IFC es el mismo byte a byte con el mismo informe de faults; solo cambia la cabecera (generador, autor y proyecto
  «Vellum»). Los psets `GA2M_*` y el espacio de nombres de los GUID se mantienen.
- La compilación ya no ejecuta los controles: deja el artefacto en DRAFT y la fase 05 lo valida.
- El delta con la revisión anterior (diff, IFC de cambios, BCF) es de la fase 06; `compilar` acepta el delta ya hecho
  (`revision_delta`, `previous_content_hash`) para escribirlo en el IFC como antes.
- No se migran `silver_to_equipment` (tablas Silver por atributo que vellum no tiene) ni la conversión de reserva de
  la capa B (sin `compat`), que nunca se usa.

## Pendiente (con el orquestador)

La cola del motor (`ops.ifc_jobs`: encolar cada versión, reservar, reintentar, revisión anterior) y el disparo al
escribir una versión nueva.

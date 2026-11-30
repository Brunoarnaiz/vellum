# Fase 05 · Validación del IFC

Cuatro controles sobre cada IFC compilado (G08 esquema, G09 IDS, G10 geometría, G11 referencia) y publicación en
`ifc_models`.

Código: `src/vellum/fase05_validacion_ifc/`. Determinista, sin IA.

## Qué entra y qué sale

| | |
|---|---|
| Entra | Lo que deja la compilación de la [fase 04](04-motor-ifc.md) (`Compilacion`): el IFC, el modelo compilado, el `Assembly` esperado y el informe de faults. El IFC de referencia del equipo, si está registrado en `documents` con `doc_type = REFERENCE_MODEL` |
| Sale | `schema_valid`, `ids_valid` y el estado en `ifc_artifacts`; las mediciones de G10 en `ifc_inspections` (sustituyen las de una validación anterior del mismo artefacto); G11 en `reference_comparisons`; `faults.json` (con los faults del inspector) y `validacion.json` junto al IFC en el bucket `reports` |
| Publica | Como mucho un IFC por equipo y revisión en `ifc_models` |

Todo en una transacción. El IFC se reabre desde disco y se tesela una sola vez: las mallas se reutilizan en G08, G10
y G11.

## Controles

| Control | Qué comprueba | Dónde queda |
|---|---|---|
| G08 | El IFC cumple el esquema (`ifcopenshell.validate`) y las comprobaciones propias: unidades en mm, jerarquía Proyecto → Sitio → equipo → piezas, GUID únicos y deterministas, un puerto por boquilla en la cara de brida, traza en cada pieza, toda la geometría se tesela y las mallas son cerradas | `ifc_artifacts.schema_valid` |
| G09 | Reglas IDS con `ifctester` (`g09_ids/ga2model.ids`): identidad, datos de diseño, boquillas con marca, tamaño y clase, puertos y traza | `ifc_artifacts.ids_valid` |
| G10 | Inspector de ida y vuelta: tesela la geometría real del IFC, sin fiarse de los psets, y la compara con el JSON y el `Assembly` esperado: envolvente, TL-TL, fondos, faldón, anillo base, silletas, altura total, posición, elevación, azimut y dirección de boquillas, bridas fuera de la envolvente y choques. Cada discrepancia es un fault `incorrecto` | `ifc_inspections` |
| G11 | Comparación por malla con el IFC de referencia del equipo, si lo hay y es comparable | `reference_comparisons` |

Tolerancias de G10 por defecto (`InspectionTolerances`): 2 mm en el diámetro de la envolvente y la posición y
elevación de boquillas, 5 mm en TL-TL, altura total, fondos, faldón, anillo base, placa base y silletas, 3 mm en el
diámetro de brida, 2 mm de holgura de brida y 0,5° en azimut y dirección de boquillas. G10 pasa solo si hay
mediciones y todas están en PASS: una que no se puede hacer (falta la malla de la pieza) queda `UNKNOWN` y cuenta como
fallo.

### G11

| Situación | Resultado | Motivo |
|---|---|---|
| Sin referencia | `SKIPPED_REFERENCE_UNAVAILABLE` | `NO_REFERENCE_IFC` |
| Referencia solo de estructura, vacía, sin recipiente ni boquillas o ilegible boquilla a boquilla | `PASS` | `REFERENCE_INCOMPATIBLE` |
| Referencia comparable | `PASS` o `FAIL` según la nota de fidelidad (mínimo 60) | |
| Fichero que no existe o no se puede leer | `REVIEW_REQUIRED` | `REFERENCE_UNREADABLE` |

G11 no cambia el estado del artefacto: decide la publicación. Si llega una referencia nueva para el equipo, el tramo
IFC vuelve a validar contra ella.

## Estado del artefacto

| Estado | Cuándo |
|---|---|
| **VALIDATED** | Pasan G08, G09 y G10 y no hay faults bloqueantes abiertos |
| **REJECTED** | Falla el esquema o la geometría (G10) |
| **DRAFT** | En otro caso: visible, pero no se publica |

Una medida que da la forma (diámetro, TL-TL) inferida por estadística (grado D) o puesta por defecto es un fault
bloqueante (`fase04_motor_ifc/faults.py`): el IFC queda en DRAFT, no se publica y la pregunta va al ingeniero. La
herencia de lo leído en la otra revisión no bloquea. Mejor preguntar que publicar una forma inventada.

Los faults bloqueantes de pesos (`VAL:WEIGHT_ORDER`, `VAL:TEST_WEIGHT`, `VAL:STEEL_WEIGHT`) no retienen el IFC: miran
atributos, no la geometría. Siguen en el informe de faults para revisarlos.

## Publicación

`publicar(db, equipment_id, rev)` deja en `ifc_models` la compilación más reciente de la **versión vigente** del JSON:
la más reciente entre `validated_extractions` y `modified_extractions` de ese equipo y revisión (con igual fecha gana
MODIFIED). Nunca busca una versión antigua que sí pasara. Se publica solo si:

- el artefacto está VALIDATED, con `schema_valid` e `ids_valid`;
- tiene mediciones de G10 y todas en PASS;
- G11 está en `PASS`, `REFERENCE_INCOMPATIBLE` o `SKIPPED_REFERENCE_UNAVAILABLE`. Un G11 ausente, `FAIL` o
  `REVIEW_REQUIRED` bloquea.

Si no se puede publicar, se quita lo publicado de ese equipo y revisión: lo publicado siempre corresponde al JSON
actual. Un JSON original REJECTED o SUPERSEDED (y sus modificaciones) no publica nada. Es idempotente.

## Cómo se encadena

G10 necesita el `Assembly` esperado de la fase 04 (`Compilacion.assembly`): llega como parámetro, no se importa. El
tramo IFC del [orquestador](../orquestador.md) lo encadena así:

```python
from vellum.fase05_validacion_ifc.controles import guardar_validacion, validar
from vellum.fase05_validacion_ifc.g11_referencia import buscar_referencia
from vellum.fase05_validacion_ifc.publicacion import publicar

eq = comp.ifc_artifact["equipment_id"]
ref = buscar_referencia(db, equipment_id=eq, tag=comp.model.tag_value)       # (ruta local, clave) o None
v = validar(comp.ifc_path, comp.model, comp.assembly, artifact_id=comp.artifact_id,
            fault_report=comp.fault_report, reference_ifc=ref and ref[0], reference_uri=ref and ref[1],
            timestamp=comp.created_at, equipment_id=eq)
guardar_validacion(db, v)
publicar(db, eq, comp.model.rev)
```

El worker lo ejecuta al llegar cada versión nueva del JSON.

## Comandos

La fase no tiene grupo propio: se ejecuta con el tramo IFC.

| Comando | Qué hace |
|---|---|
| `python -m vellum ifc run [--tag T] [--json-id ID] [--sin-publicar] …` | Compila, valida (G08–G11), compara y publica. `--sin-publicar` no refresca `ifc_models` |
| `python -m vellum ifc publicar` | Refresca `ifc_models` sin compilar |
| `python -m vellum ifc status [--tag T]` | Compilaciones por estado y lo publicado |

Opción común, antes del subcomando: `--almacen supabase | local | local:<carpeta>`. Opciones completas de `ifc run`
en la [fase 04](04-motor-ifc.md#comandos).

Sobre ficheros, sin almacén ([`../ficheros.md`](../ficheros.md)):

| Comando | Qué hace |
|---|---|
| `python -m vellum ficheros validate X.ifc [--html IDS.html]` | G08 y G09, con informe IDS en HTML opcional |
| `python -m vellum ficheros inspect X.ifc MODELO.json [--json]` | G10 |
| `python -m vellum ficheros compare NUESTRO.ifc REFERENCIA.ifc` | G11 |
| `python -m vellum ficheros compilar MODELO.json [--ref REF.ifc] [--sin-ids] …` | Compilación y G08–G11 de una vez |

## Configuración

No lee variables de entorno propias. El almacén se elige con `--almacen` o `VELLUM_ALMACEN` (por defecto
`supabase`); la conexión es común a todas las fases (ver el [README](../../README.md)).

## Tests

```bash
.venv/bin/python -m pytest tests/fase05_validacion_ifc
```

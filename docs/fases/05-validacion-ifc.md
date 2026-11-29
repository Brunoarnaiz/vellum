# Fase 05 · Validación del IFC

Cuatro controles (G08 esquema, G09 IDS, G10 geometría, G11 referencia) y publicación.

Código: `src/vellum/fase05_validacion_ifc/`. Viene de `ga2model/ifc/validate.py`, `ga2model.ids`, `inspector.py`,
`reader.py`, `ga2model/compare/` (`mesh_compare.py`, `reference_kind.py`), los controles y la publicación de
`ga2model/ifc/tables.py` y `publication.py`, y las vistas de publicación de la migración 0404 de hack-tc03.

## Controles

| Control | Qué comprueba | Dónde queda |
|---|---|---|
| G08 | El IFC cumple el esquema (`ifcopenshell.validate`) y las comprobaciones propias: mm, jerarquía, GUID únicos y deterministas, un puerto por boquilla en la cara de brida, traza en cada pieza, todo se tesela | `ifc_artifacts.schema_valid` |
| G09 | Reglas IDS (`g09_ids/ga2model.ids`): TAG, datos de diseño, boquillas, puertos y traza | `ifc_artifacts.ids_valid` |
| G10 | Inspector de ida y vuelta sobre la malla real: envolvente, TL-TL, fondos, soportes, altura total, posición, elevación, azimut y dirección de boquillas, bridas fuera de la envolvente y choques | `ifc_inspections` |
| G11 | Comparación por malla con el IFC de referencia (`documents` con `doc_type = REFERENCE_MODEL`), si es comparable | `reference_comparisons` |

Una medida que da la forma (diámetro, TL-TL) inferida por estadística (grado D) o puesta por defecto es un fault
bloqueante (`fase04_motor_ifc/faults.py`): el IFC queda en **DRAFT**, no se publica y la pregunta va al ingeniero.
La herencia de lo leído en la otra revisión no bloquea. Mejor preguntar que publicar una forma inventada.

Estado del artefacto: **VALIDATED** si pasan G08, G09 y G10 y no hay faults bloqueantes abiertos (los de pesos no
cuentan); **REJECTED** si falla el esquema o la geometría; **DRAFT** en otro caso.

## Publicación

`publicar(db, equipment_id, rev)` deja en `ifc_models` la compilación más reciente de la **versión vigente** del JSON
(la más reciente entre VALIDATED y MODIFIED; con igual fecha gana MODIFIED) si está VALIDATED, tiene G10 todo en PASS
y G11 en `PASS`, `REFERENCE_INCOMPATIBLE` o `SKIPPED_REFERENCE_UNAVAILABLE`. Si no, quita lo publicado de ese equipo y
revisión. Un JSON original REJECTED o SUPERSEDED no publica nada.

## Cómo se encadena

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

G10 necesita el `Assembly` esperado de la fase 04 (`Compilacion.assembly`): llega como parámetro, no se importa.

## Diferencias con hack-tc03

- Mismos resultados que el original (estado, G08–G11, mediciones de G10 y faults) en las muestras sintéticas y los
  ejemplos del contrato. Chamfer y Hausdorff de G11 varían un poco entre ejecuciones también en el original (teselado
  en varios hilos).
- Los resultados ya no van a `ops.execution_gates`, sino a las columnas y tablas de arriba, más `validacion.json` en
  `reports`.
- La vigencia ya no sale de la cola: cuenta la compilación más reciente de la versión vigente.

## Pendiente

El encadenado compilación → controles → delta → publicación ya está en el tramo IFC del orquestador
(`python -m vellum ifc run`, ver [`../orquestador.md`](../orquestador.md)). Falta la cola persistente y el disparo al
llegar cada versión, con la migración `ops`.

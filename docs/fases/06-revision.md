# Fase 06 · Revisión

Delta entre revisiones, Datum, su API y el servidor MCP.

Código: `src/vellum/fase06_revision/`. De momento está migrado el **delta** (`delta/`), que es lo que va en el camino
al IFC publicado. Viene de `ga2model/diff/`, `ga2model/impact/` y la parte de revisiones de
`compile_and_inspect_bundle` (`ga2model/ifc/tables.py`) de hack-tc03.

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

## Sin migrar

- El banco sintético de revisiones (`ga2model/synth/`): no está en el camino al IFC y usa los validadores de la fase 03.
- Datum (`chat/`, `chatbot/`, `rag/`), su API (`dashboard/server.py`) y el servidor MCP (`ga2mcp/`): `datum/`, `api/`
  y `mcp/` siguen vacíos.

# Fase 06 · Revisión

Delta entre revisiones, Datum, su API y el servidor MCP.

Código: `src/vellum/fase06_revision/`. De momento están migrados el **delta** (`delta/`), que es lo que va en el
camino al IFC publicado, y la consulta de **Datum** ([`datum/`](#datum-datum)). El delta viene de `ga2model/diff/`,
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
Viene de `chat/`, `chatbot/` y `rag/` de hack-tc03 (unas 9.000 líneas sin tests, escritas por un enjambre de agentes)
y se migra **por tramos**. Está el tramo 1, **solo consulta**; el resto, abajo.

| Módulo | Qué hace |
|---|---|
| `consulta/` | Del texto del ingeniero al campo: TAG, revisión y marca por coincidencia exacta; el dato por un diccionario cerrado (`conceptos`); si no está en el JSON, busca en las tablas y el texto del documento de origen. Las 5 herramientas: `consultar_campo`, `buscar_boquilla_por_servicio`, `buscar_en_documento`, `ver_evidencia`, `listar_conceptos` |
| `guias/` | Guías (skills) en Markdown: `ficha_equipo` (entra sola si hay un plano abierto en la web), `boquillas`, `evidencia`, `comparar_revisiones` |
| `catalogo` | `datum_tools`: `publicar` lleva el catálogo del código a la tabla; cada turno lee el activo. Una herramienta que escribe no corre sin su guía delante |
| `modelo` | Una vuelta en streaming por `core.ia` (API de Anthropic o AI Gateway de Vercel), por familias; Haiku por defecto (`VELLUM_DATUM_MODELO`) |
| `bucle` | Un turno: herramientas en paralelo, guías, coste y tope de contexto |
| `sesiones` | `datum_sessions`: cada conversación es de su usuario (`user_id` de Supabase Auth) |
| `turno` | Un turno de principio a fin; lo usan la CLI y, cuando llegue, la API |

Tablas (migración `20261129120000_datum`): `datum_tools` (herramientas y guías; la web lee las activas) y
`datum_sessions` (conversaciones; cada usuario lee solo las suyas). Escribe la API con la clave secreta.

```bash
python -m vellum datum publicar                       # catálogo del código → datum_tools (--ver: sin escribir)
python -m vellum datum catalogo                       # lo activo en la tabla
python -m vellum datum preguntar "presión de diseño de 80V01 rev 2" [--email ana@x.es] [--sesion ID]
```

`--almacen local:<carpeta>` va antes de la orden. Con `--email` la conversación se guarda (el correo tiene que estar
en `app_users`). `preguntar` llama al modelo.

### Cómo se ha comprobado

- Consulta: misma salida que hack-tc03 en 88 de 88 llamadas sobre el plano sintético (la batería de 60 preguntas con
  respuesta conocida y 28 casos límite de las 5 herramientas), sin ninguna confusión.
- El acceso a datos era SQL de Databricks; aquí lee por `core.almacen` y lo fijan tests propios (versión vigente por
  revisión, documentos, evidencia, búsqueda por marca, por cabecera y la línea a la derecha de un texto).
- Chat con un modelo falso (catálogo, bucle, sesiones, CLI) y migración con RLS en Postgres.
- De punta a punta con Haiku real por el AI Gateway: dos herramientas en paralelo, guía por herramienta, continuación
  de la conversación con el razonamiento firmado reenviado tal cual (0,002 USD).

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

### Lo que falta, por tramos

1. ~~Consulta~~ (este).
2. **Modificaciones** (`chatbot/`): `ver_versiones`, `planificar_modificacion` y `aplicar_modificacion` sobre
   `modified_extractions`, solo la capa B (falta confirmar con payloads reales que la ruta `EquipmentModel` del
   applier está muerta), con los planes guardados y no en memoria, y la tarjeta «Aplicar». Sin disparar Jobs: el tramo
   IFC del orquestador ya recoge las versiones MODIFIED. El diseño apunta a la Edge Function `review-apply`.
3. **API** (`api/`, FastAPI): el contrato que ya usa `apps/web` (`POST /api/chat` en SSE, `/api/chat/modelos`,
   `/sesiones`, `/sesiones/{id}`, `/tools`, `/adjuntos`) con el JWT de Supabase y las lecturas como el usuario (RLS).
   Añadir mensajes a una conversación tendrá que ser atómico en Postgres si hay varios procesos. Adjuntos → Edge
   Function `documents-upload`; `crear_html`.
4. **MCP** (`mcp/`, de `ga2mcp/`): solo lectura, con las herramientas de consulta.

No se migran: el respaldo por vectores, `SqliteStore`, el planificador con LLM (sus modos daban 400 en Sonnet y
Opus 5.5), Perplexity (sin clave en producción), el handler `sql`, `dashboard/disparo.py` (Jobs de Databricks),
`/api/chat/salud`, `rag/indice.py` (lo hace `core/contrato/capas/desglose.py`), `rag/chat.py`, `chatbot/api.py`
(nunca se montaba) y las CLIs de desarrollo de `rag` y `chatbot`.

## Sin migrar

- El banco sintético de revisiones (`ga2model/synth/`): no está en el camino al IFC y usa los validadores de la fase 03.
- De Datum, los tramos 2 a 4 de arriba: `api/` y `mcp/` siguen vacíos.

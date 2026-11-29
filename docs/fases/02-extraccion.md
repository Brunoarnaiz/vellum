# Fase 02 · Extracción

Páginas y tablas de la fase 01 → JSON crudo con cita (capa A, lecturas), en `extractions`.

Código: `src/vellum/fase02_extraccion/`. Viene de `extract/` de hack-tc03 (ver [diferencias](#qué-cambia-respecto-a-hack-tc03)).

## Qué entra y qué sale

| Paso | Entra | Sale |
|---|---|---|
| Órdenes | `documents` y `equipment` (con su `profile_id`), `processing_profiles` | Una orden por equipo y revisión del GA: GA, HDM de esa revisión (o el vigente), VESOR y ESTRUCTURA vigentes, solo los preprocesados. Se calculan al vuelo; `job_id` determinista (huella de documentos, perfil, versión de etiquetas, versión del extractor y versión de las órdenes) |
| Extracción | La orden y lo que cita: `pages` de su versión del preprocesado, `page_regions`, `text_spans`, `detected_tables`, `page_tiles` | Una fila en `extractions` (`payload` = JSON crudo validado contra la capa A, `status` EXTRACTED) y copia en Storage |

El extractor es solo determinista (sin IA): lee tablas de boquillas, cotas «EL.±», ángulos escritos en las plantas,
diámetros, TL-TL, fondos, soporte, datos de diseño y pesos. No convierte unidades ni deduce nada: eso es la fase 03.
Las cabeceras, notaciones y etiquetas en cada idioma están en `vocabulario.yaml`; un plano nuevo se cubre añadiendo
términos ahí (y subiendo su `version`, que entra en la del extractor: `det-rules-v7+vocab-4`).

Reglas de escritura:

- El JSON crudo se valida contra la capa A (`core/contrato/capas`) antes de guardarse. Si no cumple, la orden falla
  con `SCHEMA_VIOLATION` y no se escribe nada en `extractions`.
- `extraction_id` = uuid5 de la orden: repetir una orden no duplica ni cambia la fila que ya hay.
- Una extracción vigente por equipo y revisión: al guardar una nueva, las anteriores (`EXTRACTED` o `INFERRED`) pasan a
  `SUPERSEDED`. La fase 03 solo lee las vigentes.
- `n_required_missing` cuenta los `required_fields` del perfil que faltan; muchos apuntan a mala clasificación.
- `class_seen` es la clase que el extractor ve en el plano; `status` avisa si no coincide con la de `equipment`.

## Dónde deja cada cosa en Storage

```
extractions/<TAG>/rev<N>/<job_id>.lecturas.json   el JSON crudo (extractions.json_path)
extractions/<TAG>/rev<N>/<job_id>.traza.txt       la traza del extractor (qué tabla, cuántas cotas…)
```

## Cómo se ejecuta

```bash
python -m vellum extraccion ordenes            # qué se extraería y qué está pendiente
python -m vellum extraccion run                # extrae lo pendiente → extractions
python -m vellum extraccion status
python -m vellum extraccion show --tag 47T05 --rev 2 [--json]
python -m vellum extraccion evaluate --truth data/verdad [--out informe.md]
```

`run` solo extrae los equipos y revisiones con un GA preprocesado y sin extracción vigente, o con una vigente que leyó
otros documentos (llegó o se preprocesó una hoja de datos, un VESOR…: hay evidencia nueva). Un documento sin
preprocesar no entra en la orden (la orden avisa: «HDM sin preprocesar (UPLOADED)») y el JSON crudo no lo cita como
fuente. Subir la versión del extractor no reextrae los 20 equipos sola (en hack-tc03 eso disparaba extracción, juez e
IFC de todo). Reextraer con la versión de hoy es una decisión: `run --all`. `--tag`, `--limit` y `--dry-run` (extrae y valida sin escribir).
Como en la fase 01, `--almacen local:<carpeta>` (o `VELLUM_ALMACEN`) trabaja sin red.

La evaluación compara con una verdad leída a mano de los planos (`<TAG>_revN.json` de ga2ifc y sus
`correcciones.json`), que sale de planos reales y vive fuera de git: `VELLUM_DATOS/verdad` (por defecto `data/verdad`).

## Tests

```bash
.venv/bin/python -m pytest tests/fase02_extraccion
```

`test_determinista.py`: las reglas sobre una evidencia sintética. `test_extraccion.py`: órdenes, pendientes,
escritura, `SUPERSEDED`, fallos que no escriben, CLI y evaluación, con el almacén local y (con
`VELLUM_TEST_DATABASE_URL`) con Postgres y sus claves foráneas. Con `VELLUM_TEST_ALMACEN` apuntando a un almacén local
con la fase 01 de los vessels del reto, una pasada real de las 20 órdenes.

**Equivalencia con hack-tc03 (28/11).** Fase 01 de vellum sobre los 10 vessels del reto en local, `extraccion run`, y
el extractor original sobre la misma evidencia: las 20 extracciones son idénticas (mismo JSON, lectura a lectura).

## Qué cambia respecto a hack-tc03

| hack-tc03 (`extract/`) | vellum |
|---|---|
| `deterministic.py` de 945 líneas | `determinista/`, partido por responsabilidades (vocabulario, texto, página, lecturas, cotas, boquillas, orientaciones, etiquetas, carcasa, extractor); misma lógica y misma versión |
| Cola `ops.extraction_jobs`, intentos en `ops.extraction_attempts`, reserva con lease, reintentos y `DEAD_LETTER` (`worker.py`) | Órdenes calculadas al vuelo con el mismo `job_id`; cada orden se ejecuta una vez y su fallo se informa. La cola llega con el orquestador |
| `LocalBackend` (JSONL), `DatabricksBackend` (SQL de Databricks), `LocalStore` | `core/almacen` (Supabase o local); `extractions.attempt_id` queda nulo hasta que haya intentos |
| `build_equipment` (sustituto local de la clasificación) y `profiles.py` (parseaba la migración 0103) | `equipment` lo rellena la fase 01 y los perfiles se leen de `processing_profiles` |
| JSON crudo en el Volume (`uploads/extractions/…/attemptN`) | Bucket `extractions`: `<TAG>/rev<N>/<job_id>.lecturas.json` y `.traza.txt` |
| `extract jobs` + `extract run`; en Databricks solo para TAG con GA sin orden | `extraccion run` (pendiente = GA preprocesado sin extracción vigente o con evidencia nueva); `--all` para reextraer |
| Verdad en `extract/verdad/` y `~/Desktop/ga2ifc/ejemplos` | Fuera de git: `VELLUM_DATOS/verdad` (verdad y `correcciones.json` juntas) |

## Pendiente

- La cola `extraction_jobs`/`extraction_attempts`, los reintentos y el worker (orquestador).
- Generar los JSON Schema de `contracts/` con `python -m vellum schemas`.

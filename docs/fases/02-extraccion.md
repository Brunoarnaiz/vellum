# Fase 02 · Extracción

Páginas y tablas de la fase 01 → JSON crudo con cita (capa A, lecturas), en `extractions`.

Código: `src/vellum/fase02_extraccion/`.

## Qué entra y qué sale

| Paso | Entra | Sale |
|---|---|---|
| Órdenes | `documents` y `equipment` (con su `profile_id`), `processing_profiles` | Una orden por equipo y revisión del GA, calculada al vuelo |
| Extracción | La orden y lo que cita: `pages` de su versión del preprocesado, `page_regions`, `text_spans`, `detected_tables`, `page_tiles` | Una fila en `extractions` (`payload` = JSON crudo validado contra la capa A, `status` `EXTRACTED`) y copia en Storage |

### Dónde deja cada cosa en Storage

```
extractions/<TAG>/rev<N>/<job_id>.lecturas.json   el JSON crudo (extractions.json_path)
extractions/<TAG>/rev<N>/<job_id>.traza.txt       la traza del extractor (qué tabla, cuántas cotas…)
```

## Cómo funciona

### Órdenes

- Una orden por equipo y revisión del GA: el GA, la HDM de esa revisión (o la vigente), y el VESOR y la ESTRUCTURA
  vigentes. Solo entran documentos preprocesados: uno sin preprocesar no entra en la orden (la orden avisa: «HDM sin
  preprocesar (UPLOADED)») y el JSON crudo no lo cita como fuente.
- Solo equipos con perfil de procesado (`profile_id`): sin perfil no se sabe qué campos son obligatorios.
- `job_id` determinista: uuid5 de la huella de documentos, perfil, versión de etiquetas, versión del extractor,
  versión del preprocesado y versión de las órdenes. La misma orden da siempre la misma extracción.
- El worker ejecuta estas mismas órdenes, con el mismo `job_id`, en la etapa EXTRACT de `ops.jobs`, con reintentos y
  `DEAD_LETTER` (ver [`../orquestador.md`](../orquestador.md#worker)). Desde la CLI cada orden se ejecuta una vez y su
  fallo se informa.

### Qué está pendiente

`run` extrae los equipos y revisiones con un GA preprocesado y sin extracción vigente, o con una vigente que leyó otros
documentos (llegó o se preprocesó una hoja de datos, un VESOR…: hay evidencia nueva). Subir la versión del extractor
no reextrae nada solo: reextraer con la versión de hoy es una decisión, `run --all`.

### Extractor determinista

Sin IA. Lee:

- **Boquillas**: tablas con columna de marca y alguna de servicio, tipo, cara, cantidad o tamaño. Marcas normalizadas
  (N01 = N1) y grupos expandidos (L1-6, SV1÷8). El tamaño también se busca dentro de la descripción.
- **Elevaciones**: cada «EL.±» con su número junto a una marca conocida en la misma fila. Datum BTL si en ese
  documento hay un «T.L.» junto a «EL.±0.00».
- **Orientaciones**: ángulo escrito junto a una marca dentro de una planta (rótulos 0°/90°/180°/270°) y coherente con
  su posición (±30°). Una planta «TO BE DEFINED» / «HOLD» sin marcas da orientación HOLD para las boquillas conocidas.
- **Carcasa, fondos, soporte, datos de diseño y pesos**: etiqueta y valor en la misma fila, y textos de fondo
  («SEMI-ELLIPTICAL HEAD 2:1 INS.ø 4150 THK. MIN. 26»).
- **TAG**: sale del nombre del fichero (`method` `FILENAME`); casi nunca está en el plano.

No convierte unidades ni datums y no deduce nada: eso es la [fase 03](03-inferencia.md). Por eso no emite, por
ejemplo, una orientación calculada por la posición de una marca en la planta: solo los ángulos escritos.

Las cabeceras, notaciones y etiquetas en cada idioma están en `vocabulario.yaml`. Un plano nuevo (otro idioma, otra
plantilla) se cubre añadiendo términos ahí, no código, y subiendo su `version`. La versión del extractor
(`extractions.extractor_version`) es la de las reglas más la del vocabulario: `det-rules-v8+vocab-5`.

### Lo que se lee del plano en vez de inferirlo

| Qué | Ejemplo |
|---|---|
| «ID» sin puntos, solo con Ø detrás o en una cota girada | «ID Ø2950 x 13mm», «ID 2950» en vertical |
| Rótulos de TL-TL largos o en inglés llano | «DISTANCE BETWEEN TANGENTS», «DISTANCE FROM T.T.L. TO B.T.L. / DISTANCIA …» |
| Diámetro de tanque del OCR | «Int. TK #20270» (la Ø leída como «#») |
| Filas de la hoja de datos, con su unidad | «Shell ID 1250 mm», «Length between tangents 2100 mm», «Tank Diameter ID: 20.27 m», «Shell Height 22 m» |
| Secciones de la tabla que no son boquillas | «other equipment», «TOEBEHOREN – ACCESSORIES»: orejetas, placas, escaleras |
| Boquillas anuladas en el GA | «N5 (deleted)»: no existe en esa revisión, tampoco en la hoja de datos más antigua |
| «NA» en tamaño o brida | No aplica (sensores sin brida), no falta |
| Un ángulo para un grupo de marcas | «270º M6 M1», si la posición dibujada de cada marca no lo contradice |
| Pesos | No el caso «upset», ni una nota («10.- OPEN NOZZLES…»), ni la tabla de cargas en N |

Lo que no se lee, y por eso pregunta la fase 03: diámetros acotados solo con «Ø» (pueden ser exteriores), el reparto
de tramos de una columna con varios diámetros (sale sumando la cadena de virolas), cotas de boquillas en grupos que el
extractor no asocia y los ángulos que solo se deducen de la posición en el dibujo.

### Trazabilidad

Cada lectura del JSON crudo es un dato literal con su cita: documento, página, caja en puntos (`bbox`) y el id de lo
que se leyó en la fase 01 (`span_id`, `cell_id`, `region_id` o `tile_id`). Lleva el texto tal cual (`raw`), el valor
sin convertir con la unidad del plano, su estado (`VALUE`, `HOLD`, `TBD`, `NOT_APPLICABLE`, `NOT_OBSERVED`), el
método (`PDF_TEXT`, `DECODED_TEXT`, `OCR`…) y la alerta de datos no garantizados de su documento.

### Reglas de escritura

- El JSON crudo se valida contra la capa A (`core/contrato/capas`) antes de guardarse. Si no cumple, la orden falla
  con `SCHEMA_VIOLATION` y no se escribe nada en `extractions`; la copia en Storage queda para ver qué salió.
- Una orden en la que el extractor solo lee el TAG falla con `MISSING_REQUIRED`; sin páginas del GA, con
  `PREPROC_MISSING`; con un perfil que no existe, con `NO_PROFILE`.
- `extraction_id` = uuid5 de la orden: repetir una orden no duplica ni cambia la fila que ya hay.
- Una extracción vigente por equipo y revisión: al guardar una nueva, las anteriores (`EXTRACTED` o `INFERRED`) pasan
  a `SUPERSEDED`, en la misma transacción. La fase 03 solo lee las vigentes.
- `n_required_missing` cuenta los `required_fields` del perfil que faltan; muchos apuntan a mala clasificación.
- `class_seen` es la clase que el extractor ve en el plano; `extraccion status` avisa si no coincide con la de
  `equipment`.

## Comandos

| Comando | Qué hace |
|---|---|
| `python -m vellum extraccion ordenes [--tag T …] [--all]` | Órdenes que salen de `documents` y `equipment`, y cuáles están pendientes |
| `python -m vellum extraccion run [--tag T …] [--all] [--limit N] [--dry-run]` | Extrae lo pendiente → `extractions`. `--all` reextrae lo que no tenga extracción con esta versión; `--dry-run` extrae y valida sin escribir nada |
| `python -m vellum extraccion status [--tag T …]` | Extracciones por estado y la vigente de cada equipo y revisión |
| `python -m vellum extraccion show --tag T [--rev N] [--json]` | Lecturas de la extracción vigente (la última revisión si no se pasa `--rev`) |
| `python -m vellum extraccion evaluate [--truth DIR] [--out INFORME.md]` | Compara las extracciones vigentes con una verdad leída a mano |

Opción común: `--almacen supabase | local | local:<carpeta>` (o `VELLUM_ALMACEN`); con un almacén local trabaja sin
red.

**Evaluación.** La verdad es un `<TAG>_revN.json` por plano, leído a mano, con un `correcciones.json` opcional al lado.
Sale de planos reales y vive fuera de git. Por cada dato de la verdad mide cobertura (hay lectura) y acierto
(longitudes ±5 mm, ángulos ±2°, tamaños y ratings exactos), y cuenta las marcas que el extractor ve y la verdad no
tiene.

## Configuración

| Variable | Defecto | Para qué |
|---|---|---|
| `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY` | — | Almacén Supabase, como en la [fase 01](01-ingesta.md#configuración) |
| `VELLUM_ALMACEN` | `supabase` | Almacén si no se pasa `--almacen` |
| `VELLUM_DATOS` | `data` | La verdad de `evaluate` está en `VELLUM_DATOS/verdad` si no se pasa `--truth` |

## Modelos

Ninguno: el extractor es determinista, sin IA.

## Tests

```bash
.venv/bin/python -m pytest tests/fase02_extraccion
```

`test_determinista.py`, `test_tabla_boquillas.py` y `test_envolvente.py`: las reglas sobre evidencia sintética.
`test_extraccion.py`: órdenes, pendientes, escritura, `SUPERSEDED`, fallos que no escriben, CLI y evaluación, con el
almacén local y (con `VELLUM_TEST_DATABASE_URL`) con Postgres y sus claves foráneas. Con `VELLUM_TEST_ALMACEN`
apuntando a un almacén local con la fase 01 ya hecha sobre planos reales, una pasada real de todas sus órdenes.

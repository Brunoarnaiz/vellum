# Fase 01 · Ingesta

PDF → páginas, texto con coordenadas, tablas y clasificación del documento y del equipo.

Código: `src/vellum/fase01_ingesta/`. Viene de `ingest/` de hack-tc03 (ver [diferencias](#qué-cambia-respecto-a-hack-tc03)).

## Qué entra y qué sale

| Paso | Entra | Sale |
|---|---|---|
| `upload` | Carpeta local | Ficheros en el bucket `documents` (la carga del reto, bajo `datos_reto/`) |
| `register` | Ficheros del bucket `documents` | `documents` (uno por fichero, duplicados por hash, plano y revisiones) y `equipment` (el equipo nace con su primer documento, sin etiquetas) |
| `preprocess` | PDF registrados | `pages`, `page_regions`, `page_tiles`, `text_spans`, `detected_tables`, `table_cells`; imágenes en el bucket `pages`; estado y alerta de datos en `documents` |
| `classify` | Evidencia de silver | `classifications` (una propuesta por fuente y etiqueta) y las etiquetas, el perfil y el estado de `equipment`; tipo, plantilla y eje de cada documento |
| `review` | Un equipo | Lo que confirma o corrige una persona; siempre gana a la reclasificación automática |

Rutas de cada página (`pages.route`): **A** `PDF_TEXT` (capa de texto buena), **B** `FONT_MAP_FIX` (fuentes sin
Unicode, reparadas con una tabla aprendida con OCR), **C** `OCR` (texto en trazos o escaneado) y `MIXED`. Lo que no
entra por la ruta A deja una alerta de datos no garantizados en el documento, que sigue el proceso.

## Dónde deja cada cosa en Storage

Las columnas `*_path` guardan la clave del objeto dentro de su bucket:

```
documents/datos_reto/<carpetas>/<fichero>                    carga inicial del reto (source_area DATOS_RETO)
documents/uploads/planos/<plano>/rev<N>/<subida>/<fichero>   revisiones añadidas a un plano
pages/v1/<doc_id>/p001_overview.png                          vista general de cada página (pages.overview_path)
pages/v1/<doc_id>/tiles/p001_r00c00.png                      recortes a 300 ppp (page_tiles.image_path)
```

`v1` es `PREPROC_VERSION`: si cambia la lógica del preprocesado, las filas e imágenes nuevas conviven con las viejas.

## Cómo se ejecuta

```bash
make install                                   # o: pip install -e ".[almacen,ingesta,dev]"
sudo apt install tesseract-ocr tesseract-ocr-spa

python -m vellum ingesta upload ~/ruta/a/datos_reto   # a documents/datos_reto/
python -m vellum ingesta run                          # registro → preprocesado → clasificación
python -m vellum ingesta status
python -m vellum ingesta review --list                # los NEEDS_REVIEW
python -m vellum ingesta review --tag 47T05 --set SUPPORT_TYPE=FLAT_BOTTOM_ANCHORED
```

Cada paso suelto: `register`, `preprocess [--tag …] [--reprocess] [--not-route-a]`, `classify [--tag …] [--all]`,
`planos`, `link`, `add-revision`, `reset` (`python -m vellum ingesta <paso> --help`).

**Dónde escribe.** Por defecto en Supabase, con `DATABASE_URL`, `SUPABASE_URL` y `SUPABASE_SECRET_KEY` del `.env`.
Con `--almacen local:<carpeta>` (o `VELLUM_ALMACEN`) todo va a ficheros locales: sirve para probar sin red y es lo que
usan los tests. El almacén local nace con los perfiles de `processing_profiles` de las migraciones.

**Sin IA por defecto.** OCR con Tesseract, tablas con el OCR y clasificación solo con reglas. La IA se pide:

| Flag | Qué hace | Necesita |
|---|---|---|
| `preprocess --ocr auto` / `azure` | Azure Document Intelligence en las rutas B y C (texto y tablas) | `AZURE_DI_ENDPOINT`, `AZURE_DI_KEY` |
| `preprocess --vision haiku` | Tablas con rejilla de las rutas C y mixta leídas por Claude Haiku (Sonnet si no cuadra) | `ANTHROPIC_API_KEY`, `pip install -e '.[ia]'` |
| `classify --llm [--model sonnet]` | La propuesta de Claude se suma a las reglas | Lo mismo |

## Tests

```bash
.venv/bin/python -m pytest tests/fase01_ingesta tests/core
```

Sin red ni datos del reto: los PDF se generan en el propio test. Con `VELLUM_TEST_DATABASE_URL` apuntando a un
Postgres desechable, el almacén y la CLI se prueban también contra las migraciones reales (claves foráneas incluidas);
cómo levantarlo, en `tests/conftest.py`.

## Qué cambia respecto a hack-tc03

| hack-tc03 (`ingest/`) | vellum |
|---|---|
| Volume de Databricks, Parquet subido y `MERGE` | `core/almacen`: Postgres (COPY a una tabla temporal + `INSERT … ON CONFLICT`) y la API de Storage; o ficheros locales |
| `bronze.*`, `silver.*`, `ref.*` | Todo en `public` (la capa va en el comentario de cada tabla) |
| `documents.volume_path` | `documents.storage_path` (clave en el bucket `documents`); el `doc_id` sale de esa clave |
| Claves foráneas sin hacer cumplir | Se cumplen: el registro da de alta el equipo, el lote de un preprocesado entra en una transacción (o todo o nada) y las páginas se actualizan en su sitio porque las citan las clasificaciones |
| `sec.document_acl` y `sec.is_admin()` | Aún no: llegan con las tablas `sec` |
| `--dry-run --from-cache` / `--from-run` (simulación con Parquet) | `--almacen local:<carpeta>`; `preprocess --dry-run` deja filas (JSON) e imágenes en local |
| Claude por los endpoints de Databricks | API de Anthropic. El clasificador ya no fuerza la herramienta (Sonnet 5.5 no lo admite): `tool_choice` auto con la herramienta en modo estricto |
| Por defecto con IA en local (`--ocr auto`, `--vision haiku`, LLM) | Por defecto sin IA; se pide con su flag |
| `ingest/tessdata/` (48 MB en git, para Databricks sin apt) | Fuera del repo: Tesseract del sistema o `VELLUM_TESSDATA` |
| `tables.py` y `classify.py` de más de 1 000 líneas | `tablas/` y `clasificacion/`, partidos por responsabilidades |
| Variables `GA2M_*` | `VELLUM_*` |

Arreglos de paso: el registro ya no convierte en «duplicado de su copia» a un original que se borró y se vuelve a
registrar, y volver a registrar no cambia números de revisión.

## Pendiente

- Los Jobs y el orquestador que encadenan las fases (`core/orquestador`, la cola `extraction_jobs` hacia la fase 02).
- El acceso por documento y usuario (`sec`), y con él la reserva de acceso de «añadir revisión».
- El botón de subida de la web (`supabase/functions/documents-upload`), que hará lo mismo que `upload` + `register`.

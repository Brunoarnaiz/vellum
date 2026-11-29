# Fase 01 · Ingesta

PDF → páginas, texto con coordenadas, tablas y clasificación del documento y del equipo.

Código: `src/vellum/fase01_ingesta/`. Viene de `ingest/` de hack-tc03 (ver [diferencias](#qué-cambia-respecto-a-hack-tc03)).

## Qué entra y qué sale

| Paso | Entra | Sale |
|---|---|---|
| `upload` | Carpeta local | Ficheros en el bucket `documents` (la carga del reto, bajo `datos_reto/`) |
| `register` | Ficheros del bucket `documents` | `documents` (uno por fichero, duplicados por hash, plano y revisiones), `equipment` (el equipo nace con su primer documento, sin etiquetas) y `plan_acl` (el acceso de cada plano nuevo) |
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

## Acceso por plano

Lo define la migración `supabase/migrations/20261128140000_sec.sql`. La unidad de acceso es el **plano**
(`doc_family_id`): el original y todas sus revisiones se ven juntos, así que la revisión vigente es la misma para todos
los que ven el plano.

| Tabla | 1 fila = |
|---|---|
| `app_users` | Un usuario de Supabase Auth con su perfil, `ADMIN` o `USER`. Se crea sola al darse de alta (rol `USER`) |
| `plan_acl` | El acceso de un plano: `EXAMPLE` (lo ve todo el mundo) o `PRIVATE` (su dueño, los ADMIN y los miembros), con su dueño y su equipo. Todo documento apunta a la fila de su plano |
| `plan_members` | Un plano compartido con un usuario, para leer (`READ`) o también añadirle revisiones (`WRITE`) |

- Lo que deriva de un documento (páginas, texto, tablas, celdas y sus imágenes en Storage) se ve si se ve su plano; lo
  que es de un equipo (etiquetas, JSON, IFC, deltas), si se ve algún plano del equipo. Los catálogos los ve cualquier
  usuario con sesión; `anon` no ve nada.
- La web solo lee (rol `authenticated`, políticas RLS). Escriben el worker, la CLI y las Edge Functions con la clave
  secreta, que se salta RLS: por eso la fase 01 comprueba en código quién puede escribir (lo mismo que
  `sec.puede_escribir_plan`).
- Un plano nuevo de `datos_reto/` nace `EXAMPLE`; uno subido, `PRIVATE` de quien lo sube (`register --owner CORREO`; sin
  dueño solo lo ven los ADMIN). Añadir una revisión pide ser dueño, ADMIN o miembro con `WRITE`
  (`add-revision --owner CORREO`): un plano de ejemplo solo lo amplían los ADMIN, y así una revisión privada nunca cambia
  la vigente de un plano público. Al desligar un documento (`link --unlink`), su plano nuevo copia el acceso y los
  miembros del que tenía.

```bash
python -m vellum ingesta users --email ana@empresa.es --role ADMIN       # el primer ADMIN, con la clave secreta
python -m vellum ingesta access --tag 47T05                               # acceso de los planos de un equipo
python -m vellum ingesta access --plan GAD_47T05_rev1.pdf --set PRIVATE --owner ana@empresa.es --share bea@empresa.es:WRITE
```

## Cómo se ejecuta

```bash
make install                                   # o: pip install -e ".[almacen,ingesta,dev]"
sudo apt install tesseract-ocr tesseract-ocr-spa

python -m vellum ingesta upload ~/ruta/a/datos_reto   # a documents/datos_reto/
python -m vellum ingesta run [--owner CORREO]         # registro → preprocesado → clasificación
python -m vellum ingesta status
python -m vellum ingesta review --list                # los NEEDS_REVIEW
python -m vellum ingesta review --tag 47T05 --set SUPPORT_TYPE=FLAT_BOTTOM_ANCHORED
```

Cada paso suelto: `register`, `preprocess [--tag …] [--reprocess] [--not-route-a]`, `classify [--tag …] [--all]`,
`planos`, `link`, `add-revision`, `access`, `users`, `reset` (`python -m vellum ingesta <paso> --help`).

**Ficheros que no caben.** Storage admite como mucho `VELLUM_STORAGE_MAX_MB` por fichero (50 por defecto, el límite del
plan gratuito de Supabase). `upload` sube un IFC más grande comprimido como `<TAG>.ifcZIP` (el formato comprimido del
estándar, que ifcopenshell abre igual: G11 lo usa como referencia sin más); cualquier otro fichero que no cabe no se
sube y se avisa. El visor de la web solo abre `.ifc`, así que una referencia `.ifcZIP` no aparece en él.

**Un documento malo no para el resto.** Si el almacén rechaza el lote de un preprocesado, se guarda documento a
documento: el que no entra queda `FAILED` con el error en `ingest_error` y los demás siguen. El carácter nulo (U+0000),
que Postgres no admite en `text` ni en `jsonb` y que algunas fuentes Type3 rotas usan como código de letra, se guarda
como ␀ (U+2400) en `text_raw` y `original_span`.

**Dónde escribe.** Por defecto en Supabase, con `DATABASE_URL`, `SUPABASE_URL` y `SUPABASE_SECRET_KEY` del `.env`.
Con `--almacen local:<carpeta>` (o `VELLUM_ALMACEN`) todo va a ficheros locales: sirve para probar sin red y es lo que
usan los tests. El almacén local nace con los perfiles de `processing_profiles` de las migraciones.

**Sin IA por defecto.** OCR con Tesseract, tablas con el OCR y clasificación solo con reglas. La IA se pide:

| Flag | Qué hace | Necesita |
|---|---|---|
| `preprocess --ocr auto` / `azure` | Azure Document Intelligence en las rutas B y C (texto y tablas) | `AZURE_DI_ENDPOINT`, `AZURE_DI_KEY` |
| `preprocess --vision haiku` | Tablas con rejilla de las rutas C y mixta leídas por Claude Haiku (Sonnet si no cuadra) | `ANTHROPIC_API_KEY` o `VERCEL_AI_GATEWAY`, `pip install -e '.[ia]'` |
| `classify --llm [--model sonnet]` | La propuesta de Claude se suma a las reglas | Lo mismo |

Claude va por `vellum.core.ia`: la API de Anthropic si hay `ANTHROPIC_API_KEY`; si no, el AI Gateway de Vercel con
`VERCEL_AI_GATEWAY` (mismo SDK, IDs `anthropic/claude-haiku-5.5`…). `VELLUM_LLM_SONNET=haiku` hace que nunca se use
Sonnet. Las dos llamadas piden esfuerzo bajo y dejan margen en `max_tokens`: con el razonamiento por defecto de los
modelos 5.5 las respuestas se cortaban, y sin razonar nada Haiku cuenta peor las celdas de una tabla.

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
| `sec.document_acl`: acceso por documento, filtros de Databricks | `plan_acl` + `plan_members` + `app_users`: acceso por plano (todas sus revisiones juntas), políticas RLS de Supabase y también los ficheros de Storage |
| Una rev3 privada quitaba la vigencia a la rev2 pública para todos | Añadir revisión pide poder escribir en el plano: la vigente es la misma para todos los que lo ven |
| `--dry-run --from-cache` / `--from-run` (simulación con Parquet) | `--almacen local:<carpeta>`; `preprocess --dry-run` deja filas (JSON) e imágenes en local |
| Claude por los endpoints de Databricks | API de Anthropic. El clasificador ya no fuerza la herramienta (Sonnet 5.5 no lo admite): `tool_choice` auto con la herramienta en modo estricto |
| Por defecto con IA en local (`--ocr auto`, `--vision haiku`, LLM) | Por defecto sin IA; se pide con su flag |
| `ingest/tessdata/` (48 MB en git, para Databricks sin apt) | Fuera del repo: Tesseract del sistema o `VELLUM_TESSDATA` |
| `tables.py` y `classify.py` de más de 1 000 líneas | `tablas/` y `clasificacion/`, partidos por responsabilidades |
| Variables `GA2M_*` | `VELLUM_*` |

Arreglos de paso: el registro ya no convierte en «duplicado de su copia» a un original que se borró y se vuelve a
registrar, y volver a registrar no cambia números de revisión. Con los planos del reto subidos como carga privada
(29/11): `run` pasa `--owner` al registro (antes se caía), el carácter nulo de `HDM_KX-V-0016` ya no tumba el lote y
`KX-C-0003.ifc` (56 MB) entra como `.ifcZIP`.

## Pendiente

- ~~Los Jobs y el orquestador que encadenan las fases~~: hecho, el worker (`python -m vellum worker run`, ver
  [`../orquestador.md`](../orquestador.md#worker)) preprocesa y clasifica lo que se sube y lo pasa a la fase 02.
- La web: que el dueño cambie el acceso o comparta desde la interfaz (hoy, `access` con la clave secreta) y que las
  Edge Functions de subida escriban `plan_acl` igual que `register`.
- Políticas de Storage para los buckets `extractions`, `ifc` y `reports` cuando sus rutas estén fijadas (hoy, solo ADMIN).
- El botón de subida de la web (`supabase/functions/documents-upload`), que hará lo mismo que `upload` + `register`.

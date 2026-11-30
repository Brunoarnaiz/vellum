# Fase 01 · Ingesta

PDF → páginas, texto con coordenadas, tablas y clasificación del documento y del equipo.

Código: `src/vellum/fase01_ingesta/`.

## Qué entra y qué sale

| Paso | Entra | Sale |
|---|---|---|
| `upload` | Carpeta local | Ficheros en el bucket `documents` |
| `register` | Ficheros del bucket `documents` | `documents` (uno por fichero, con duplicados, plano y revisiones), `equipment` (el equipo nace con su primer documento, sin etiquetas) y `plan_acl` (el acceso de cada plano nuevo) |
| `preprocess` | PDF registrados | `pages`, `page_regions`, `page_tiles`, `text_spans`, `detected_tables`, `table_cells`; imágenes en el bucket `pages`; estado y alerta de datos en `documents` |
| `classify` | Evidencia de esas seis tablas | `classifications` (una propuesta por fuente y etiqueta); etiquetas, perfil y estado en `equipment`; tipo, plantilla y eje de cada documento en `documents` |
| `review` | Un equipo | Lo que confirma o corrige una persona |

La subida desde la web (Edge Function `documents-upload`) hace lo mismo que `upload` + `register`, acceso del plano
incluido. El [worker](../orquestador.md#worker) preprocesa y clasifica lo registrado y lo pasa a la fase 02.

### Nombres de fichero

El nombre da el TAG, el tipo y la revisión. Es solo una pista: la clasificación lo contrasta con el contenido.

| Nombre | Tipo propuesto |
|---|---|
| `GAD_<TAG>[_revN].pdf` | GA (plano de disposición general) |
| `HDM_<TAG>[_revN].pdf` | DATASHEET (hoja de datos mecánicos) |
| `VESOR_<TAG>.pdf` | ORIENTATION (orientación de boquillas) |
| `ESTRUCTURA_<TAG>.pdf` | STRUCTURE |
| `<TAG>.ifc` · `<TAG>.ifcZIP` | REFERENCE_MODEL (IFC de referencia) |
| `<NOMBRE>-revN.pdf` | GA si el nombre lleva `GA`, si no OTHER; el TAG es el nombre sin la revisión |

Un PDF cuyo nombre no da TAG se registra y se preprocesa, pero no entra en ningún equipo.

### Dónde deja cada cosa en Storage

Las columnas `*_path` guardan la clave del objeto dentro de su bucket:

```
documents/datos_reto/<carpetas>/<fichero>                    carga de ejemplo (source_area DATOS_RETO)
documents/uploads/planos/<plano>/rev<N>/<subida>/<fichero>   revisiones añadidas a un plano (UPLOAD)
documents/uploads/<lo que sea>                               otras subidas (UPLOAD)
pages/v1/<doc_id>/p001_overview.png                          vista general de cada página (pages.overview_path)
pages/v1/<doc_id>/tiles/p001_r00c00.png                      recortes a 300 ppp (page_tiles.image_path)
```

`v1` es `PREPROC_VERSION`: si cambia la lógica del preprocesado, las filas e imágenes nuevas conviven con las viejas.

## Cómo funciona

### Registro

- Cada fichero del bucket es una fila de `documents`. El `doc_id` es un uuid5 de su clave en el bucket: el mismo
  fichero da siempre el mismo id.
- Duplicados por hash del contenido (SHA-256), nunca por texto. El original es el ya registrado; si no, el que está en
  la carpeta de su TAG; si no, el primero por ruta. La copia queda `DUPLICATE` y no se procesa.
- Un plano (`doc_family_id`) agrupa el original y sus revisiones. En `datos_reto/` lo propone el nombre (TAG + tipo).
  Lo subido en otra carpeta es un plano propio hasta que se enlaza con `link` o entra con `add-revision`. Lo fijado a
  mano o desde la web no lo cambia un registro posterior.
- Con el plano fijado se deducen la revisión vigente (`is_latest`), a cuál sustituye cada una (`supersedes_doc_id`) y
  cuál es el original (`revision_of_doc_id`). Volver a registrar no cambia números de revisión.

### Preprocesado: rutas de cada página

Cada página se mide y se lee por una ruta (`pages.route`):

| Ruta | Cuándo | Cómo se lee el texto |
|---|---|---|
| **A** `PDF_TEXT` | Capa de texto buena | La capa de texto tal cual |
| **B** `FONT_MAP_FIX` | Fuentes sin tabla Unicode (texto ilegible) | Tabla código → carácter aprendida con OCR; si la página no queda legible, pasa a C |
| **C** `OCR` | Texto en trazos o página escaneada | OCR de la página entera a 300 ppp |
| `MIXED` | Parte con capa de texto, parte no | A donde hay capa de texto legible, C en el resto |

- El OCR solo añade lo que la capa de texto legible no tiene. Los recortes a 300 ppp se generan siempre (salvo
  `--no-tiles`).
- Lo que no entra por la ruta A deja una alerta de datos no garantizados en el documento (`data_alert`,
  `data_alert_pages`, `data_alert_detail`). El documento sigue el proceso y la alerta viaja con cada lectura.
- Un documento que falla queda `FAILED` con el error en `ingest_error`; los demás del lote siguen. Cada lote entra en
  una transacción; si el almacén lo rechaza, se guarda documento a documento.
- El carácter nulo (U+0000), que Postgres no admite en `text` ni en `jsonb` y que algunas fuentes Type3 rotas usan
  como código de letra, se guarda como ␀ (U+2400) en `text_raw` y `original_span`.

### Clasificación

- Cada fuente propone un valor con su confianza y su cita: nombre de fichero (`FILENAME`), TAG, carpeta (`FOLDER`),
  reglas sobre el texto (`TEXT_RULES`) y, si se pide, el LLM (`LLM`). Todas quedan en `classifications`; las que
  deciden llevan `is_applied`.
- Etiquetas del equipo: `FAMILY`, `EQUIPMENT_CLASS`, `SUPPORT_TYPE`, `UNIT_SYSTEM`, `DESIGN_CODE`, `FLANGE_STANDARD`.
  De familia y clase sale el perfil de `processing_profiles` (`STATIC_VESSEL`, `STATIC_TANK`, `ROTATING_GENERIC`;
  `GENERIC` si no encaja ninguno).
- `AUTO_OK` si las fuentes coinciden en familia, clase y soporte, la confianza de familia y clase es ≥ 0,80 y el perfil
  no es el de reserva. Si no, `NEEDS_REVIEW` con el motivo en `review_reason`.
- Lo que confirma (`CONFIRMED`) o corrige (`OVERRIDDEN`) una persona con `review` gana siempre: una reclasificación
  automática posterior no lo cambia, solo avisa si las fuentes proponen otra cosa.
- Cada cambio de etiquetas sube `equipment.label_version`.

### Acceso por plano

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
- Ficheros: los buckets `documents`, `pages` e `ifc` se leen con `sec.puede_ver_fichero` (el plano o el equipo tiene
  que ser visible). El resto de buckets solo se lee con la clave secreta.
- Un plano nuevo de `datos_reto/` nace `EXAMPLE`; uno subido, `PRIVATE` de quien lo sube (`register --owner CORREO`;
  sin dueño solo lo ven los ADMIN).
- Añadir una revisión pide ser dueño, ADMIN o miembro con `WRITE` (`add-revision --owner CORREO`). Un plano de ejemplo
  solo lo amplían los ADMIN: una revisión privada nunca cambia la vigente de un plano público.
- Al desligar un documento (`link --unlink`), su plano nuevo copia el acceso y los miembros del que tenía.

## Comandos

```bash
make install                                   # o: pip install -e ".[almacen,ingesta]" (y ".[ia]" para la IA opcional)
sudo apt install tesseract-ocr tesseract-ocr-spa

python -m vellum ingesta upload ~/ruta/a/planos       # a documents/datos_reto/ (planos de ejemplo)
python -m vellum ingesta run [--owner CORREO]         # registro → preprocesado → clasificación
python -m vellum ingesta status
python -m vellum ingesta review --list                # los NEEDS_REVIEW
python -m vellum ingesta review --tag 62T02 --set SUPPORT_TYPE=FLAT_BOTTOM_ANCHORED
```

| Comando | Qué hace |
|---|---|
| `upload CARPETA [--prefix P] [--force] [--dry-run]` | Sube una carpeta al bucket `documents`, bajo `datos_reto/` por defecto (`--prefix ''` para la raíz). No resube lo que ya está con el mismo tamaño |
| `register [--prefix P] [--owner CORREO] [--dry-run]` | Bucket `documents` → `documents`, equipos nuevos y acceso de los planos nuevos |
| `preprocess [--tag T …] [--limit N] [--reprocess] [--not-route-a] [--no-tiles] [--workers N] [--batch N] [--ocr MOTOR] [--vision haiku\|none] [--dry-run]` | PDF en `UPLOADED`, `MEASURED` o `FAILED` → las seis tablas e imágenes. `--reprocess` incluye los ya preprocesados; `--not-route-a`, solo los que tienen alguna página fuera de la ruta A (para repetirlos con otro motor de OCR); `--dry-run` deja filas (JSON) e imágenes en local |
| `classify [--tag T …] [--all] [--llm] [--model haiku\|sonnet] [--dry-run]` | Por defecto, los equipos con documentos sin clasificar; `--all`, todos |
| `review [--list] \| --tag T [--set ETIQUETA=VALOR …] [--note TEXTO] [--dry-run]` | Sin `--set` confirma las etiquetas actuales; con `--set` las corrige (`EQUIPMENT_CLASS=COLUMN SUPPORT_TYPE=SKIRT …`) |
| `run [--prefix P] [--owner CORREO] [--tag T …] [--no-tiles] [--workers N] [--batch N] [--ocr MOTOR] [--vision …] [--llm] [--model …]` | `register` → `preprocess` → `classify` y `status` |
| `planos [--tag T …] [--only-revised]` | Planos con sus revisiones y cómo se enlazó cada una |
| `link --doc DOC (--to DOC \| --unlink) [--rev N] [--dry-run]` | Enlace a mano: un documento pasa a ser revisión del plano de otro, o plano propio |
| `add-revision FICHERO --of DOC [--owner CORREO] [--user U] [--dry-run]` | Sube un PDF como la siguiente revisión de un plano (lo mismo que el botón de la web) |
| `access [--tag T …] \| --plan DOC [--set EXAMPLE\|PRIVATE] [--owner CORREO] [--share CORREO[:WRITE] …] [--unshare CORREO …] [--dry-run]` | Lista el acceso de los planos o lo cambia |
| `users [--list] \| --email CORREO (--role ADMIN\|USER \| --active \| --inactive) [--dry-run]` | Perfiles de usuario. Los usuarios se dan de alta en Supabase Auth; aquí solo cambia su rol |
| `azure-check [PDF] [--page N] [--rows N]` | Prueba la clave de Document Intelligence con una página; no escribe nada |
| `status` | Filas por tabla, documentos por estado, alertas y equipos |
| `reset (--all \| --doc DOC_ID …) --yes` | Borra la carga para repetirla. Los ficheros del bucket `documents` y los perfiles de usuario se quedan |

`DOC` es un `doc_id` o un nombre de fichero. Opción común: `--almacen supabase | local | local:<carpeta>`. Ayuda de
cada paso: `python -m vellum ingesta <paso> --help`.

```bash
python -m vellum ingesta users --email ana@empresa.es --role ADMIN       # el primer ADMIN, con la clave secreta
python -m vellum ingesta access --tag 62T02                               # acceso de los planos de un equipo
python -m vellum ingesta access --plan GAD_62T02_rev1.pdf --set PRIVATE --owner ana@empresa.es --share bea@empresa.es:WRITE
```

**Ficheros que no caben.** Storage admite como mucho `VELLUM_STORAGE_MAX_MB` por fichero. `upload` sube un IFC más
grande comprimido como `<TAG>.ifcZIP` (el formato comprimido del estándar, que ifcopenshell abre igual); cualquier
otro fichero que no cabe no se sube y se avisa. El visor de la web solo abre `.ifc`, así que una referencia `.ifcZIP`
no aparece en él.

**Dónde escribe.** Por defecto en Supabase. Con `--almacen local:<carpeta>` (o `VELLUM_ALMACEN`) todo va a ficheros
locales: sirve para probar sin red y es lo que usan los tests. El almacén local nace con los perfiles de
`processing_profiles` de las migraciones.

## Configuración

Las variables se leen del entorno o del `.env` del directorio de trabajo (o de uno superior).

| Variable | Defecto | Para qué |
|---|---|---|
| `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY` | — | Almacén Supabase (obligatorias con `--almacen supabase`). `SUPABASE_SERVICE_ROLE_KEY` vale en lugar de la secreta |
| `VELLUM_ALMACEN` | `supabase` | Almacén si no se pasa `--almacen` |
| `VELLUM_CACHE_DIR` | `~/.cache/vellum` | Copias locales de lo que se baja de Storage |
| `VELLUM_OUT_DIR` | `out/ingesta` | Carpeta local de trabajo: imágenes antes de subirlas y salidas de `--dry-run` |
| `VELLUM_STORAGE_MAX_MB` | `50` | Tamaño máximo de un fichero en Storage (el límite del plan gratuito de Supabase) |
| `VELLUM_USUARIO` | usuario del sistema | Nombre que queda en `uploaded_by` y en las revisiones humanas |
| `VELLUM_TESSERACT` | — | `tesserocr` fuerza la librería `tesserocr` aunque haya ejecutable `tesseract` |
| `VELLUM_TESSDATA` | — | Carpeta con los `.traineddata` para `tesserocr` (sin ejecutable `tesseract` instalado) |
| `AZURE_DI_ENDPOINT`, `AZURE_DI_KEY` | — | Azure Document Intelligence (`--ocr auto` o `azure`) |
| `AZURE_DI_API_VERSION` | `2024-11-30` | Versión de la API de Document Intelligence |
| `AZURE_DI_FEATURES` | `ocrHighResolution` | Extras de Document Intelligence (si el recurso no lo admite, se reintenta sin él) |
| `ANTHROPIC_API_KEY` | — | Claude por la API de Anthropic (visión y clasificación con LLM) |
| `VERCEL_AI_GATEWAY` (o `AI_GATEWAY_API_KEY`) | — | Claude por el AI Gateway de Vercel si no hay `ANTHROPIC_API_KEY` |
| `VELLUM_LLM_MODEL` | `haiku` | Modelo de `classify --llm` si no se pasa `--model` |
| `VELLUM_LLM_HAIKU`, `VELLUM_LLM_SONNET`, `VELLUM_LLM_OPUS` | — | Remapean cada familia a otro modelo (ver [Modelos](#modelos)) |

## Modelos

Sin IA por defecto: OCR con Tesseract, tablas con el OCR y clasificación solo con reglas. El worker no llama a
modelos de pago (ni visión ni LLM); su motor de OCR se elige con `worker run --ocr`. Hay tres usos opcionales, cada
uno con su flag:

| Flag | Qué hace | Necesita |
|---|---|---|
| `preprocess --ocr auto` / `azure` | Azure Document Intelligence (`prebuilt-layout`) lee texto y tablas de las rutas B, C y mixta. `auto` lo usa si hay credenciales y, si no, Tesseract. Si Azure falla, Tesseract (si está instalado) queda de reserva | `AZURE_DI_ENDPOINT`, `AZURE_DI_KEY` |
| `preprocess --vision haiku` | Las tablas con rejilla de las rutas C y mixta las transcribe Claude con visión | `ANTHROPIC_API_KEY` o `VERCEL_AI_GATEWAY`; `pip install -e '.[ia]'` |
| `classify --llm [--model haiku\|sonnet]` | La propuesta de Claude se suma a las reglas | Lo mismo |

**Tablas con visión** (`preprocesado/vision.py`). Cada tabla con rejilla de líneas se recorta a 300 ppp y Haiku la
transcribe celda a celda. La estructura no la decide el modelo: las líneas del plano dicen cuántas filas y celdas hay,
se le dan, y la respuesta solo se acepta si cuadra con ellas. Si no cuadra, o la tabla es tan ancha que no cabe a
250 ppp, pasa a Sonnet; si tampoco cuadra, la tabla se queda con el OCR. El modelo no da posiciones: cada texto va a
la caja de su celda, que sale de las líneas. Una celda que el modelo no lee con seguridad («UNKNOWN») queda sin valor.
Con `--ocr azure` (o `auto` con credenciales) las tablas vienen del modelo de maquetación de Azure y la visión no se
usa.

**Clasificación con LLM** (`clasificacion/llm.py`). Claude recibe un resumen de la evidencia y la vista general del
GA, y devuelve cada etiqueta con su confianza y una cita literal. Su confianza tiene un tope de 0,85, y de 0,40 si la
cita no aparece en la evidencia. Si el modelo falla o no responde con la herramienta, el equipo se decide solo con
reglas.

Recomendación:

| Uso | Modelo | Por qué |
|---|---|---|
| Visión (`--vision haiku`) | Haiku, con Sonnet de reserva (lo que ya hace) | Haiku lee igual que Sonnet a 300 ppp y cuesta unas 15 veces menos |
| Clasificación (`--llm`) | **Sonnet**: `--model sonnet` o `VELLUM_LLM_MODEL=sonnet` | Una etiqueta de equipo equivocada se arrastra por todo el pipeline |

En las pruebas del proyecto solo se ha usado Haiku.

Claude va por `vellum.core.ia`: la API de Anthropic si hay `ANTHROPIC_API_KEY`; si no, el AI Gateway de Vercel con
`VERCEL_AI_GATEWAY` (mismo SDK, IDs `anthropic/claude-haiku-5.5`…). Los modelos se piden por familia;
`VELLUM_LLM_HAIKU`, `VELLUM_LLM_SONNET` y `VELLUM_LLM_OPUS` cambian el modelo de cada una (`VELLUM_LLM_SONNET=haiku`:
visión sin modelo de reserva y nunca Sonnet). Las dos llamadas piden esfuerzo de razonamiento bajo y dejan margen en
`max_tokens`, porque el razonamiento cuenta dentro del tope.

Guía completa: [`../modelos.md`](../modelos.md).

## Tests

```bash
.venv/bin/python -m pytest tests/fase01_ingesta tests/core
```

Sin red ni planos reales: los PDF se generan en el propio test. Con `VELLUM_TEST_DATABASE_URL` apuntando a un
Postgres desechable, el almacén y la CLI se prueban también contra las migraciones reales (claves foráneas incluidas);
cómo levantarlo, en `tests/conftest.py`.

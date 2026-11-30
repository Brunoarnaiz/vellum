# Vellum

**Un IFC que sabe de dónde viene.**

Vellum convierte los planos de disposición general (GA) de equipos, en PDF, en un modelo IFC4. Cada dimensión,
boquilla y dato de diseño del modelo apunta a la página, la caja y las palabras del plano de donde sale, con su unidad
y su confianza. Lo que el plano no dice no se inventa en silencio: se infiere con su grado y su motivo o se convierte
en una pregunta para el ingeniero, y una forma inferida sin respaldo no se publica.

Es la continuación de **GA2MODEL**, el proyecto del reto TC03 de IndesIAHack 2026, rehecho sobre **Supabase**
(Postgres, Storage, Auth y Edge Functions) en lugar de Databricks. En el código y en las docs, «viene de hack-tc03»
indica de qué parte del repo del hackathon sale cada pieza.

## Del PDF al IFC

```mermaid
flowchart LR
  PDF["PDF del GA<br/>y hojas de datos"] --> F01["01 · Ingesta"]
  F01 --> F02["02 · Extracción<br/>JSON crudo con cita"]
  F02 --> F03["03 · Inferencia<br/>JSON definitivo + preguntas"]
  F03 --> F04["04 · Motor IFC"]
  F04 --> F05["05 · Validación<br/>G08–G11"]
  F05 --> IFC[("IFC publicado")]
  F04 -- "con revisión anterior" --> F06["06 · Revisión<br/>delta, IFC de cambios y BCF"]
```

| Fase | Qué hace | Código | Detalle |
|---|---|---|---|
| 01 · Ingesta | PDF → páginas, texto con coordenadas (PyMuPDF y, en escaneados, OCR con Tesseract), tablas y clasificación del documento y del equipo | `src/vellum/fase01_ingesta` | [01-ingesta](docs/fases/01-ingesta.md) |
| 02 · Extracción | Extractor determinista: tablas de boquillas, cotas, ángulos y datos de diseño → JSON crudo con cita (capa A) | `src/vellum/fase02_extraccion` | [02-extraccion](docs/fases/02-extraccion.md) |
| 03 · Inferencia | Resuelve conflictos entre lecturas, hereda entre revisiones e infiere lo que falta con grado y motivo → JSON definitivo (capa B) y las preguntas mínimas | `src/vellum/fase03_inferencia` | [03-inferencia](docs/fases/03-inferencia.md) |
| 04 · Motor IFC | Geometría e IFC4 con GUID deterministas, un puerto por boquilla y la traza en cada pieza | `src/vellum/fase04_motor_ifc` | [04-motor-ifc](docs/fases/04-motor-ifc.md) |
| 05 · Validación | G08 esquema, G09 reglas IDS, G10 geometría frente al JSON y G11 frente a un IFC de referencia; publica solo lo que pasa | `src/vellum/fase05_validacion_ifc` | [05-validacion-ifc](docs/fases/05-validacion-ifc.md) |
| 06 · Revisión | Diff entre revisiones por causa raíz y disciplina, IFC de cambios y BCF; **Datum**, el asistente que consulta el modelo y propone cambios auditados | `src/vellum/fase06_revision` | [06-revision](docs/fases/06-revision.md) |

El **orquestador** encadena las fases, que no se importan entre sí: un worker toma de la cola `ops.jobs` cada plano
subido y lo lleva hasta su IFC publicado ([`docs/orquestador.md`](docs/orquestador.md)).

Del PDF al IFC no interviene ningún modelo de lenguaje. Los LLM (API de Anthropic o AI Gateway de Vercel) solo entran
en Datum y en opciones que hay que pedir de forma explícita: clasificación con LLM y tablas con visión en la fase 01,
y una segunda opinión en los casos dudosos de la fase 03.

## Arquitectura

| Pieza | Qué hace | Dónde |
|---|---|---|
| Supabase | Postgres con RLS en todas las tablas y acceso por plano (un plano y sus revisiones van juntos); Storage para PDF, páginas, JSON, IFC e informes; Auth; la Edge Function `documents-upload` | [`supabase/`](supabase/) |
| Worker | Python 3.12 en Docker. Escucha la cola `ops.jobs` y ejecuta las fases 01 → 06 | `src/vellum/core/orquestador/worker`, [`infra/`](infra/README.md) |
| Web | Gestor de planos y revisiones, visor 3D del IFC, comparación entre revisiones, la evidencia de cada dato sobre el plano y el chat de Datum (Vite + React + TypeScript, en Vercel) | [`apps/web/`](apps/web/README.md) |
| API de Datum | FastAPI con el JWT de Supabase: lee con los permisos del usuario que pregunta | `src/vellum/fase06_revision/api`, `apps/datum-api` |

El mapa de la base (qué fase lee y escribe cada tabla) está en [`docs/base-de-datos.html`](docs/base-de-datos.html).

## Estructura

```
src/vellum/
  core/                   contrato JSON (capas A y B), almacén (Supabase o local), IA, normas y orquestador
  fase01_ingesta/ … fase06_revision/
supabase/
  migrations/             el esquema: tablas, seguridad, Datum, web, integraciones y la cola ops
  functions/              Edge Functions (Deno)
  tests/                  pgTAP
apps/web/                 dashboard
apps/datum-api/           entrada de Vercel para la API de Datum
tests/                    pytest, una carpeta por fase
contracts/                JSON Schema y ejemplos del contrato entre fases
examples/samples/         muestras sintéticas para probar sin datos
bench/                    banco de medición
infra/                    imagen Docker del worker
docs/                     una página por fase, el orquestador, la CLI de ficheros y el mapa de la base
scripts/                  utilidades (genera docs/base-de-datos.html)
```

## Probarlo

### Solo con Python, sin base de datos

```bash
make install                                                    # .venv con todos los extras (Python 3.12)
.venv/bin/python -m vellum ficheros samples --out out/samples   # 6 equipos sintéticos → IFC, informe IDS y validación
.venv/bin/python -m vellum ficheros compilar examples/samples/V-102.json \
    --anterior examples/samples/V-101.json --out out/compilar   # dos revisiones: G08–G11, IFC de cambios, delta y BCF
```

Tarda unos segundos y no necesita red. Los `.ifc` se abren con cualquier visor IFC. El resto de comandos sobre ficheros
está en [`docs/ficheros.md`](docs/ficheros.md).

### Con Supabase

```bash
cp .env.example .env              # cada variable dice de dónde sale
supabase start                    # Supabase local con las migraciones (o `make db-push` contra un proyecto)
.venv/bin/python -m vellum --help # un grupo por fase, más ifc, worker, datum y ficheros
```

El camino completo (subir los planos, registrarlos, dar el primer ADMIN con `ingesta users` y dejar el worker en
marcha; el OCR de los escaneados necesita Tesseract instalado en el sistema) está en [`docs/fases/01-ingesta.md`](docs/fases/01-ingesta.md) y [`docs/orquestador.md`](docs/orquestador.md).
La web se levanta con `npm run dev` en `apps/web` ([`apps/web/README.md`](apps/web/README.md)).

Los planos, las hojas de datos y los secretos no entran nunca en git: los datos reales viven fuera del repo
(`data/` o `$VELLUM_DATOS`) y los tests que los necesitan se saltan si no están.

## Desplegarlo en tu propia infraestructura

Nada del repo apunta a un proyecto concreto: todo sale de tu `.env` y de las variables de cada despliegue.

1. **Supabase**: crea un proyecto, rellena `.env` desde `.env.example` y aplica el esquema y la Edge Function:
   `supabase link --project-ref <ref>`, `make db-push` y `supabase functions deploy documents-upload`. En
   Authentication, decide si se permite crear cuentas o las das tú; el primer ADMIN se da con
   `python -m vellum ingesta users --email … --role ADMIN`.
2. **Planos**: `python -m vellum ingesta upload <carpeta>` los sube y `python -m vellum ingesta run` los registra,
   preprocesa y clasifica; o se suben desde la web y los procesa el worker ([`docs/fases/01-ingesta.md`](docs/fases/01-ingesta.md)).
3. **Worker**: la imagen de [`infra/`](infra/README.md) en cualquier sitio que mantenga un contenedor encendido, con
   `DATABASE_URL`, `SUPABASE_URL` y `SUPABASE_SECRET_KEY`. No necesita claves de modelos.
4. **Web**: un proyecto de Vercel con raíz `apps/web` y `VITE_SUPABASE_URL` y `VITE_SUPABASE_PUBLISHABLE_KEY`
   ([`apps/web/README.md`](apps/web/README.md)).
5. **Datum** (opcional, es lo único que gasta en modelos): `apps/datum-api/desplegar.sh` con tu `VERCEL_TOKEN`, las
   variables de tu Supabase, tu clave de modelos y `VELLUM_DATUM_ORIGENES` con la URL de tu web; después
   `python -m vellum datum publicar` y `VITE_DATUM_API_URL` en la web ([`docs/fases/06-revision.md`](docs/fases/06-revision.md#datum-datum)).

## Comprobaciones

`make ci` hace en local lo mismo que el CI sin Docker: lint, tests de Python, Edge Functions (Deno) y build de la
web. `make test-db` pasa los pgTAP de `supabase/tests` (antes, `supabase db start`). En GitHub lo corre
[`.github/workflows/ci.yml`](.github/workflows/ci.yml) en cada pull request y en `main`, con un Postgres desechable
para los tests que lo necesitan; no usa secretos ni llama a modelos.

## Estado

| | |
|---|---|
| Probado de punta a punta | Recipientes (vessels) del reto, del PDF al IFC publicado, sobre Supabase |
| Worker | La imagen está lista ([`infra/`](infra/README.md)); sin un worker en marcha, un plano subido desde la web se queda en `UPLOADED` |
| Fuera de alcance por ahora | Equipos mecánicos (bombas, compresores): se paran en la fase 02 y la fase 03 todavía no tiene un camino para máquinas |
| Diseñado, sin código | Las Edge Functions de integraciones (`review-apply`, `events-dispatch`, `crm-webhook`, `email-inbound`, `api-v1`) y el scoreboard del jurado |

## Documentación

| | |
|---|---|
| [`docs/`](docs/README.md) | Índice: una página por fase, el orquestador, la CLI de ficheros y el mapa de la base |
| [`supabase/functions/`](supabase/functions/README.md) | Edge Functions |
| [`infra/`](infra/README.md) | El worker en Docker |
| [`contracts/`](contracts/README.md) | El contrato JSON entre fases |
| [`.env.example`](.env.example) | Todas las variables, con de dónde sale cada una |

# Vellum

**Un IFC que sabe de dónde viene.**

Vellum lee los planos de disposición general (GA) y las hojas de datos de tus equipos, en PDF, y entrega un modelo
**IFC4 validado** en el que cada cota, cada boquilla y cada dato de diseño apunta a la página, el recuadro y las
palabras del plano de donde sale. Lo que hoy es una tarde de remodelado a mano y de cotejar cifras pasa a ser una
revisión: el ingeniero ve el modelo, ve la evidencia de cada número y solo contesta lo que el plano no dice.

Se instala entero en **tu infraestructura**: tu proyecto de Supabase, tu worker, tu web. Del PDF al IFC no interviene
ningún modelo de lenguaje, así que tus planos no tienen por qué salir de casa.

## Por qué Vellum

- **Trazabilidad de punta a punta.** Cada valor del modelo lleva su cita (documento, página, recuadro y palabras) o su
  inferencia (regla, grado de confianza A–D y motivo). El visor resalta la evidencia sobre el plano con un clic.
- **No inventa.** Lo que el plano no dice se infiere con su grado y su motivo o se convierte en una pregunta para el
  ingeniero. Un diámetro o una longitud entre tangentes inferidos sin respaldo bloquean la publicación.
- **Determinista.** El mismo plano da el mismo JSON, el mismo IFC y los mismos GUID. Sin modelos de lenguaje en el
  camino crítico: reproducible, auditable y sin coste por plano.
- **Validado antes de publicar.** Cuatro controles: G08 esquema IFC4 y comprobaciones propias, G09 reglas IDS, G10
  geometría frente al JSON y G11 frente a un IFC de referencia. Solo se publica lo que pasa.
- **Revisiones bajo control.** Al llegar una revisión nueva, Vellum calcula qué ha cambiado por causa raíz y
  disciplina, genera un IFC de cambios y un BCF para tu herramienta de coordinación.
- **Datum, el asistente.** Pregunta en lenguaje natural por cualquier equipo y responde con el valor exacto y su
  evidencia; propone cambios del modelo que solo se aplican cuando el ingeniero los aprueba, con auditoría.
- **Seguro por diseño.** Postgres con RLS en todas las tablas y acceso por plano (un plano y sus revisiones van
  juntos): cada usuario ve lo suyo, lo compartido y los ejemplos.

## Cómo funciona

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

| Fase | Qué hace | Detalle |
|---|---|---|
| 01 · Ingesta | PDF → páginas, texto con coordenadas (PyMuPDF y, en escaneados, OCR con Tesseract), tablas y clasificación del documento y del equipo | [01-ingesta](docs/fases/01-ingesta.md) |
| 02 · Extracción | Extractor determinista: tablas de boquillas, cotas, ángulos, datos de diseño y pesos → JSON crudo con cita (capa A) | [02-extraccion](docs/fases/02-extraccion.md) |
| 03 · Inferencia | Concilia lecturas, hereda entre revisiones e infiere lo que falta con grado y motivo → JSON definitivo (capa B) y las preguntas mínimas | [03-inferencia](docs/fases/03-inferencia.md) |
| 04 · Motor IFC | Geometría e IFC4 con GUID deterministas, un puerto por boquilla y la traza en cada pieza | [04-motor-ifc](docs/fases/04-motor-ifc.md) |
| 05 · Validación | G08–G11 y publicación de la compilación vigente que pasa los controles | [05-validacion-ifc](docs/fases/05-validacion-ifc.md) |
| 06 · Revisión | Diff entre revisiones, IFC de cambios, BCF y Datum | [06-revision](docs/fases/06-revision.md) |

Un **worker** encadena las fases sobre la cola `ops.jobs`: un plano subido desde la web llega solo hasta su IFC
publicado, con reservas, reintentos y varios workers en paralelo si hace falta ([orquestador](docs/orquestador.md)).

## Arquitectura

| Pieza | Qué hace | Dónde corre |
|---|---|---|
| **Supabase** | Postgres (datos, RLS, cola), Storage (PDF, páginas, JSON, IFC, informes), Auth y la Edge Function `documents-upload` | Tu proyecto de Supabase |
| **Worker** | Python 3.12 en Docker: escucha la cola y ejecuta las fases 01 → 06 | Cualquier sitio que mantenga un contenedor encendido: VM, Kubernetes, Cloud Run, Fly.io, Railway… |
| **Web** | Gestor de planos y revisiones, visor 3D del IFC, comparación entre revisiones, evidencia sobre el plano y chat de Datum (Vite + React, sitio estático) | Cualquier hosting estático: Vercel, Netlify, S3 + CloudFront, nginx… |
| **API de Datum** (opcional) | FastAPI con el JWT de Supabase: lee con los permisos de quien pregunta | Un servidor Python o Vercel (`apps/datum-api`) |

El mapa de la base de datos (qué fase lee y escribe cada tabla) está en [`docs/base-de-datos.html`](docs/base-de-datos.html).

## Pruébalo en cinco minutos, sin infraestructura

```bash
git clone <url-del-repo> vellum && cd vellum
make install                                                    # .venv con Python 3.12 y todos los extras
.venv/bin/python -m vellum ficheros samples --out out/samples   # 6 equipos sintéticos → IFC, informe IDS y validación
.venv/bin/python -m vellum ficheros compilar examples/samples/V-102.json \
    --anterior examples/samples/V-101.json --out out/compilar   # dos revisiones: G08–G11, IFC de cambios, delta y BCF
```

Sin base de datos ni red. Abre los `.ifc` con cualquier visor IFC y el informe `.ids.html` en el navegador. El resto
de comandos sobre ficheros está en [`docs/ficheros.md`](docs/ficheros.md).

¿Quieres verlo leer un plano de verdad? [`bench/sinteticos`](bench/sinteticos/README.md) genera planos GA en PDF con
la densidad de los de una gran ingeniería (una columna con 33 boquillas, siete tablas bilingües y una revisión con
cambios reales), junto con su verdad, y pasa el pipeline entero en local, sin Supabase, puntuando campo a campo.

## Instalación en tu infraestructura

### Qué necesitas

| | Para qué | Obligatorio |
|---|---|---|
| Un proyecto de **Supabase** | Base de datos, ficheros, usuarios y la Edge Function de subida | Sí |
| Un sitio para el **worker** (Docker) | Procesar los planos | Sí |
| Un **hosting estático** | La web | Sí, para usar la web |
| Un servidor **Python** o Vercel | La API de Datum | Solo con Datum |
| Una clave de **Anthropic** o del **AI Gateway de Vercel** | Datum y las opciones con IA ([modelos](docs/modelos.md)) | No |

En la máquina desde la que se instala: `git`, Python 3.12, Node 22, la [CLI de Supabase](https://supabase.com/docs/guides/local-development/cli/getting-started)
y Docker.

### 1. Entorno

```bash
git clone <url-del-repo> vellum && cd vellum
make install            # crea .venv con todos los extras
cp .env.example .env    # cada variable explica de dónde sale
```

### 2. Supabase

Crea un proyecto en [supabase.com](https://supabase.com/dashboard) (elige la región donde deban vivir tus datos) y
rellena en `.env`:

| Variable | Dónde está en el panel de Supabase |
|---|---|
| `SUPABASE_URL` | Project Settings → Data API |
| `SUPABASE_PUBLISHABLE_KEY` | Project Settings → API Keys (pública) |
| `SUPABASE_SECRET_KEY` | Project Settings → API Keys (secreta: solo en servidor) |
| `DATABASE_URL` | Botón «Connect» → Session pooler |

Aplica el esquema y despliega la Edge Function:

```bash
supabase login
supabase link --project-ref <ref-del-proyecto>
make db-push                                    # tablas, RLS, buckets de Storage y la cola ops
supabase functions deploy documents-upload      # la subida de planos desde la web
.venv/bin/python -m vellum worker estado        # comprueba que llega a la base y que la cola existe
```

### 3. Usuarios

1. En Authentication → URL Configuration, pon la URL de tu web como **Site URL** y añádela a **Redirect URLs**.
2. Decide quién entra. Recomendado: desactiva el alta libre (Authentication → Sign In / Providers → *Allow new users
   to sign up*) e invita a cada usuario desde Authentication → Users.
3. Da el primer administrador (el usuario tiene que existir ya en Auth):

   ```bash
   .venv/bin/python -m vellum ingesta users --email ana@tuempresa.com --role ADMIN
   ```

Cada plano es privado de quien lo sube; se comparte con `python -m vellum ingesta access --plan … --share
correo[:WRITE]` y los ADMIN lo ven todo ([acceso por plano](docs/fases/01-ingesta.md)).

### 4. Worker

```bash
docker build -f infra/worker.Dockerfile -t vellum-worker .
docker run --rm --env-file .env vellum-worker worker estado
docker run -d --restart unless-stopped --env-file .env --name vellum-worker vellum-worker
```

Necesita `DATABASE_URL`, `SUPABASE_URL` y `SUPABASE_SECRET_KEY`; no abre puertos ni usa claves de modelos. Usa el
pooler en modo sesión (o la conexión directa) para que reciba los avisos al instante. Variables, escalado y
plataformas: [`infra/`](infra/README.md).

### 5. Web

```bash
cd apps/web
cp .env.example .env.local     # VITE_SUPABASE_URL y VITE_SUPABASE_PUBLISHABLE_KEY (y VITE_DATUM_API_URL con Datum)
npm ci && npm run build        # sitio estático en dist/
```

Sube `dist/` a tu hosting y redirige las rutas desconocidas a `index.html`. En Vercel basta con un proyecto con raíz
`apps/web` y esas variables: `vercel.json` ya lo configura todo ([`apps/web`](apps/web/README.md)).

### 6. Datum (opcional)

La API corre en cualquier servidor Python detrás de HTTPS:

```bash
pip install -e '.[almacen,datum]'
python -m vellum datum servir --host 0.0.0.0 --puerto 8000
```

o en Vercel con `apps/datum-api/desplegar.sh`. Variables: `DATABASE_URL`, `SUPABASE_URL`,
`SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, tu clave de modelos (`ANTHROPIC_API_KEY` o `VERCEL_AI_GATEWAY`),
`VELLUM_DATUM_MODELO=sonnet` y `VELLUM_DATUM_ORIGENES` con la URL de tu web. Después:

```bash
python -m vellum datum publicar     # carga las herramientas y guías de Datum en tu base (tabla datum_tools)
```

y pon `VITE_DATUM_API_URL` en la web y vuelve a compilarla. Detalle: [Datum](docs/fases/06-revision.md).

### 7. Primeros planos

Desde la web (**Subir plano**) o en lote:

```bash
.venv/bin/python -m vellum ingesta upload /ruta/a/los/planos --prefix proyecto-x   # al bucket documents
.venv/bin/python -m vellum ingesta register --prefix proyecto-x --owner ana@tuempresa.com
```

El worker recoge cada documento registrado y lo lleva hasta el IFC. Para seguirlo: `python -m vellum worker estado`
y `python -m vellum ifc status`, o la propia web.

### 8. Ajústalo a tu empresa

Vellum viene afinado con planos de recipientes de una ingeniería EPC. Para que lea bien los tuyos, revisa tus
convenciones de TAG y de nombres de fichero, los perfiles por tipo de equipo, el vocabulario del extractor y las reglas
de empresa: qué tabla o fichero tocar en cada caso está en [`docs/configuracion-empresa.md`](docs/configuracion-empresa.md).

### Lista de comprobación para producción

- La clave secreta de Supabase solo en el worker, la API de Datum y tu `.env`; nunca en la web ni en git.
- Alta libre de usuarios desactivada, o con dominio y confirmación por correo.
- Copias de seguridad del proyecto de Supabase activadas (PITR en los planes de pago).
- Con Datum: presupuesto o límite de gasto en la cuenta del proveedor de modelos.
- Plan de Supabase acorde al volumen: el plan gratuito limita cada fichero a 50 MB (`VELLUM_STORAGE_MAX_MB`) y pausa
  los proyectos inactivos.

## Modelos recomendados

Del PDF al IFC no hay modelos. Donde son opcionales, recomendamos:

| Agente | Modelo |
|---|---|
| Tablas con visión (fase 01) | Haiku, con Sonnet de reserva automática |
| Clasificación con LLM (fase 01) | Sonnet |
| Juez de casos dudosos (fase 03) | Opus |
| Datum, consultas | Sonnet por defecto; Haiku para búsquedas puntuales |
| Datum, modificaciones y comparativas | Opus |

En las pruebas del proyecto solo se ha usado Haiku; las recomendaciones de Sonnet y Opus son las de diseño para
producción. Proveedores, variables y control de coste: [`docs/modelos.md`](docs/modelos.md).

## Calidad

- Más de 800 tests de Python (con un Postgres desechable para los que tocan la base), tests de las Edge Functions en
  Deno y pgTAP sobre las políticas de seguridad.
- CI en GitHub Actions en cada pull request ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)): lint, tests,
  build de la web, Edge Functions, pgTAP e imagen del worker. No usa secretos ni llama a modelos.
- En local, `make ci` hace lo mismo sin Docker y `make test-db` pasa los pgTAP.

## Estado

Probado de punta a punta con los **recipientes** (vessels) de los planos reales del reto: del PDF al IFC publicado.
Los equipos mecánicos (bombas, compresores) todavía no están soportados. Lo que viene después está en la
[hoja de ruta](docs/hoja-de-ruta.md).

## Estructura

```
src/vellum/
  core/                   contrato JSON (capas A y B), almacén (Supabase o local), IA, normas y orquestador
  fase01_ingesta/ … fase06_revision/
supabase/                 migraciones, Edge Functions y pgTAP
apps/web/                 la web
apps/datum-api/           entrada de Vercel para la API de Datum
infra/                    imagen Docker del worker
tests/                    pytest, una carpeta por fase
contracts/                JSON Schema y ejemplos del contrato entre fases
examples/samples/         muestras sintéticas
bench/                    banco de medición: backtest de la inferencia y planos sintéticos con su verdad
docs/                     fases, orquestador, modelos, CLI de ficheros, mapa de la base y hoja de ruta
```

## Documentación

| | |
|---|---|
| [`docs/`](docs/README.md) | Una página por fase, el orquestador, los modelos, la CLI de ficheros, el mapa de la base y la hoja de ruta |
| [`infra/`](infra/README.md) | El worker en Docker |
| [`apps/web/`](apps/web/README.md) | La web |
| [`supabase/functions/`](supabase/functions/README.md) | Edge Functions |
| [`contracts/`](contracts/README.md) | El contrato JSON entre fases |
| [`.env.example`](.env.example) | Todas las variables, con de dónde sale cada una |

## Licencia

Vellum es software libre con licencia [MIT](LICENSE), en todo el repositorio: puedes usarlo, modificarlo y
desplegarlo en tu empresa, también con fines comerciales, manteniendo el aviso de copyright.

Algunas dependencias tienen licencias propias; revísalas antes de desplegar:

| Dependencia | Licencia | Dónde entra |
|---|---|---|
| [PyMuPDF](https://pymupdf.readthedocs.io/) | AGPL-3.0 o licencia comercial de Artifex | Ingesta y la imagen del worker. Si la AGPL no encaja en tu empresa, necesitas la licencia comercial |
| ifcopenshell, ifctester, ifcdiff | LGPL-3.0 | Motor IFC, validación y diferencias entre revisiones |
| psycopg | LGPL-3.0 | Conexión con Postgres |
| web-ifc | MPL-2.0 | Visor 3D de la web |

El resto (pydantic, numpy, trimesh, shapely, FastAPI, three.js, pdf.js, React…) son MIT, BSD o Apache-2.0.

## Origen

Vellum nace de **GA2MODEL**, el proyecto del reto TC03 de IndesIAHack 2026, y lo rehace sobre Supabase para que
cualquier empresa pueda instalarlo en su propia infraestructura. En el código, «viene de hack-tc03» indica de qué
parte del repo del hackathon sale cada pieza.

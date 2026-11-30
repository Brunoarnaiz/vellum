# Vellum

**Un IFC que sabe de dónde viene.**

Vellum convierte planos de disposición general (GA) de equipos estáticos en PDF en un modelo IFC4. Cada dimensión,
boquilla y dato de diseño del modelo apunta a la página, la caja y las palabras del plano de donde sale, con su unidad,
su confianza y la regla que lo dedujo si no estaba escrito. Lo que el plano no dice no se inventa: queda vacío, con un
aviso y, si hace falta, una pregunta para el ingeniero.

Funciona sobre Supabase (Postgres, Auth, Storage y una Edge Function), un worker en Python que lleva cada plano del
PDF al IFC publicado y una web para revisar los planos, ver el 3D y comparar revisiones. Cada empresa lo instala en
su propio proyecto: el repositorio no lleva ninguna clave ni ningún identificador de despliegue.

- [Qué hace](#qué-hace)
- [Pruébalo sin instalar nada más](#pruébalo-sin-instalar-nada-más)
- [Instalarlo en tu empresa](#instalarlo-en-tu-empresa)
- [Estado y límites](#estado-y-límites)
- [Desarrollo](#desarrollo)
- [Licencia](#licencia)

## Qué hace

```mermaid
flowchart LR
  PDF["GA en PDF"] --> F1["01 · Ingesta<br/>texto, tablas, tipo de equipo"]
  F1 --> F2["02 · Extracción<br/>lecturas con cita"]
  F2 --> F3["03 · Inferencia<br/>modelo y preguntas"]
  F3 --> F4["04 · Motor IFC"]
  F4 --> F5["05 · Validación<br/>G08–G11"]
  F5 --> IFC["IFC4 publicado"]
  F3 -. "preguntas" .-> ING(["Ingeniero"])
  ING -. "respuestas y cambios" .-> F3
  F5 --> F6["06 · Revisión<br/>delta entre revisiones, BCF, Datum"]
```

| Fase | Qué hace | Documentación |
|---|---|---|
| 01 · Ingesta | Registra los PDF, saca el texto con sus coordenadas (OCR si el plano está escaneado), detecta tablas y clasifica el documento y el equipo | [`docs/fases/01-ingesta.md`](docs/fases/01-ingesta.md) |
| 02 · Extracción | Lee del plano, sin IA: tabla de boquillas, cotas, ángulos, diámetros, TL-TL, fondos, soporte, datos de diseño y pesos. Cada lectura con su cita | [`docs/fases/02-extraccion.md`](docs/fases/02-extraccion.md) |
| 03 · Inferencia | Convierte las lecturas en un modelo del equipo: cruza lecturas, aplica reglas de física, norma y proyecto, valida la ingeniería (espesores, rating de bridas, prueba hidráulica, pesos, capacidad) y deja las preguntas mínimas | [`docs/fases/03-inferencia.md`](docs/fases/03-inferencia.md) |
| 04 · Motor IFC | Del modelo al IFC4: envolvente, fondos, faldón, patas o silletas, boquillas con bridas ASME, puertos y traza por pieza | [`docs/fases/04-motor-ifc.md`](docs/fases/04-motor-ifc.md) |
| 05 · Validación | Cuatro controles sobre el IFC (esquema, IDS, geometría y referencia) y publicación | [`docs/fases/05-validacion-ifc.md`](docs/fases/05-validacion-ifc.md) |
| 06 · Revisión | Qué cambió entre dos revisiones, su impacto y un BCF; y Datum, el asistente que responde con el dato exacto y su evidencia en el plano | [`docs/fases/06-revision.md`](docs/fases/06-revision.md) |

El [orquestador](docs/orquestador.md) encadena las fases con una cola en Postgres; ninguna fase importa de otra.

Cuatro reglas guían todo el código:

- **Trazable.** Cada valor dice de dónde sale: una lectura del plano (página y caja), una regla (con su grado: física,
  norma, proyecto o estadística) o una persona.
- **Nada inventado.** Un dato que no sale del plano es `null` más un aviso. Si la forma del equipo (diámetro, TL-TL)
  no se lee y solo se puede estimar, el IFC no se publica: se pregunta.
- **Determinista.** El camino del PDF al IFC no usa IA. El mismo plano da el mismo IFC, byte a byte. La IA es opcional
  y va aparte (ver [modelos de IA](#modelos-de-ia-y-coste)).
- **Revisable.** Lo dudoso acaba en una pregunta corta para el ingeniero, no en un valor plausible.

## Pruébalo sin instalar nada más

Sin Supabase, en tu máquina (Python 3.12):

```bash
git clone <url-de-este-repositorio> vellum && cd vellum
make install && source .venv/bin/activate

# un IFC a partir del modelo de ejemplo, con los cuatro controles
python -m vellum ficheros compilar contracts/ejemplos/EJ-V-0001_rev1.modelo.json
```

Y con un plano tuyo, del PDF al IFC, con el almacén en una carpeta local:

```bash
export VELLUM_ALMACEN=local:out/demo
mkdir -p entrada/Vessels/V-101 && cp /ruta/a/GAD_V-101_rev1.pdf entrada/Vessels/V-101/
python -m vellum ingesta upload entrada
python -m vellum ingesta register
python -m vellum worker run --una-vez --ocr none   # --ocr tesseract si el PDF es escaneado
python -m vellum ifc status                         # el IFC queda en out/demo/storage/ifc/…/model.ifc
```

El nombre `GAD_<TAG>_rev<N>.pdf` es solo una pista para el TAG y la revisión: la clasificación lo contrasta con el
contenido. También se reconocen `HDM_` (hoja de datos), `VESOR_` (orientaciones) y `<TAG>.ifc` (modelo de referencia).
Más comandos sobre ficheros en [`docs/ficheros.md`](docs/ficheros.md).

## Instalarlo en tu empresa

Todo corre en cuentas tuyas: tu proyecto de Supabase, tu contenedor para el worker y tu alojamiento para la web. Nada
pasa por la infraestructura de los autores.

### Las piezas

```mermaid
flowchart LR
  subgraph SB["Tu proyecto de Supabase"]
    DB[("Postgres<br/>tablas, RLS y cola")]
    ST[("Storage<br/>PDF, páginas, IFC")]
    AU["Auth"]
    EF["Edge Function<br/>documents-upload"]
  end
  WEB["Web estática<br/>apps/web"] -->|"clave pública + sesión"| SB
  WK["Worker Python<br/>contenedor"] -->|"clave secreta"| DB
  WK --> ST
  WEB -.->|"chat (opcional)"| DAT["API de Datum"]
  DAT --> DB
  DAT -.->|"tu clave"| LLM["Claude"]
```

| Pieza | ¿Hace falta? | Dónde corre |
|---|---|---|
| Supabase | Sí | Supabase en la nube, en el plan y la región que elijas. Supabase también se puede autoalojar con Docker; con Vellum no lo hemos probado |
| Worker | Sí: es quien procesa los planos | Cualquier sitio que mantenga un contenedor encendido: un servidor con Docker, Fly.io, Railway, Render, Cloud Run con una instancia mínima. No vale una función serverless: un plano escaneado tarda minutos |
| Web | Para usarlo con interfaz | Cualquier alojamiento estático: Vercel, Netlify, Cloudflare Pages, un nginx |
| API de Datum | No: solo para el chat | Vercel (hay script) o cualquier servidor con Python |

### Requisitos

- Python 3.12 y [Supabase CLI](https://supabase.com/docs/guides/cli) 2.x.
- Docker, para el worker.
- Node 22, para compilar la web.
- Tesseract con español e inglés, solo si vas a ejecutar el worker fuera de Docker y tienes planos escaneados. La
  imagen ya lo trae.

### 1. Crea el proyecto de Supabase

En [supabase.com/dashboard](https://supabase.com/dashboard), un proyecto nuevo. Apunta la contraseña de la base que
pongas al crearlo. Del panel del proyecto necesitarás:

| Dato | Dónde está |
|---|---|
| Referencia del proyecto (20 letras) | En la URL del panel |
| URL (`https://<ref>.supabase.co`) | Project Settings → Data API |
| Clave pública (`sb_publishable_…`) | Project Settings → API Keys |
| Clave secreta (`sb_secret_…`) | Project Settings → API Keys |
| Cadena de conexión | Connect → **Session pooler** (puerto 5432) |

### 2. Configura el entorno

```bash
git clone <url-de-este-repositorio> vellum && cd vellum
make install && source .venv/bin/activate
cp .env.example .env
```

Rellena el `.env`: cada variable dice de dónde sale. Para empezar bastan `SUPABASE_PROJECT_REF`, `SUPABASE_URL`,
`SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `SUPABASE_DB_PASSWORD` y `DATABASE_URL`. El `.env` no entra
nunca en git.

### 3. Crea las tablas, la seguridad y los buckets

```bash
supabase login
supabase link --project-ref <tu-ref>        # deja el enlace en supabase/.temp/, que no entra en git
make db-push                                # aplica supabase/migrations
supabase functions deploy documents-upload  # la subida de planos desde la web
```

Las migraciones crean:
- las tablas;
- las políticas RLS: cada usuario ve solo sus planos y los compartidos;
- la cola del worker (`ops.jobs`);
- los buckets privados `documents`, `pages`, `extractions`, `ifc`, `reports` y `datum`.

La Edge Function recibe la URL y las claves del propio Supabase: no hay que configurarle secretos.

### 4. Configura el acceso

En Authentication → URL Configuration:
- **Site URL:** la URL donde vas a publicar la web.
- **Redirect URLs:** esa URL con `/**` y `http://localhost:5173/**`.

El alta y el acceso con enlace mandan correos. Para producción configura tu propio SMTP en la sección de correo de
Authentication: el correo integrado de Supabase está limitado a unos pocos mensajes por hora. Si no quieres altas libres,
desactiva «Allow new users to sign up» y da de alta a cada persona desde Authentication → Users.

El primer administrador: crea su usuario (desde la web o desde Authentication → Users) y dale el rol:

```bash
python -m vellum ingesta users --email tu.nombre@tu-empresa.com --role ADMIN
```

### 5. Arranca el worker

```bash
docker build -f infra/worker.Dockerfile -t vellum-worker .
docker run --rm --env-file .env vellum-worker worker estado          # ¿llega a la base y ve la cola?
docker run -d --restart unless-stopped --env-file .env --name vellum-worker vellum-worker
```

El worker necesita `DATABASE_URL`, `SUPABASE_URL` y `SUPABASE_SECRET_KEY`. No abre puertos y no necesita claves de
modelos de IA. Escucha los avisos de Postgres, así que un plano subido desde la web empieza a procesarse al momento.
Necesita unos 2 GB de memoria por cada plano A0 escaneado. Más opciones (OCR, varias réplicas) en
[`infra/README.md`](infra/README.md).

### 6. Publica la web

La web es un sitio estático (Vite y React) que solo lleva la clave pública: lee con las políticas RLS y sube los
planos a través de la Edge Function.

```bash
cd apps/web
cp .env.example .env.local     # VITE_SUPABASE_URL y VITE_SUPABASE_PUBLISHABLE_KEY de tu proyecto
npm ci && npm run build        # deja el sitio en dist/
```

- **En Vercel**, con tu cuenta:
  1. Ejecuta `vercel link --project <nombre> [--scope <equipo>]`. Deja `.vercel/` en local, fuera de git.
  2. Pon `VITE_SUPABASE_URL` y `VITE_SUPABASE_PUBLISHABLE_KEY` en las variables del proyecto.
  3. Despliega con `vercel deploy --prod`.

  También puedes conectar el repositorio con **Root Directory = `apps/web`**: `vercel.json` ya fija la compilación.
- **En otro alojamiento**: sirve `dist/` y reescribe a `index.html` toda ruta que no sea `/assets/`.

Las variables `VITE_*` se fijan al compilar y son públicas por diseño. La clave secreta no va nunca en la web.

### 7. Datum, el asistente (opcional)

Datum responde preguntas sobre los planos con el valor exacto y su evidencia, y puede proponer cambios al modelo. Usa
Claude a través de tu clave de Anthropic (`ANTHROPIC_API_KEY`) o de tu AI Gateway de Vercel (`VERCEL_AI_GATEWAY`).

1. **Publica el catálogo de herramientas** una vez, y otra cada vez que actualices Vellum:

   ```bash
   python -m vellum datum publicar
   ```
2. **Despliega la API.** Tiene dos caminos:
   - **Vercel:** `apps/datum-api/desplegar.sh`, con `VERCEL_TOKEN` en el `.env` y `VERCEL_SCOPE` solo si usas un
     equipo de Vercel. Antes, en ese proyecto de Vercel, define estas variables:
     - `DATABASE_URL`;
     - `SUPABASE_URL`, `SUPABASE_SECRET_KEY` y `SUPABASE_PUBLISHABLE_KEY`;
     - la clave del modelo;
     - `VELLUM_DATUM_ORIGENES`, con la URL de tu web;
     - `VELLUM_CACHE_DIR=/tmp/vellum`.

     Cambia la región de `apps/datum-api/vercel.json` por la más cercana a tu Supabase.
   - **Tu servidor:** `pip install -e ".[almacen,datum]"` y `python -m vellum datum servir --host 0.0.0.0 --puerto 8000`,
     detrás de un proxy con HTTPS y con las mismas variables.
3. **Conecta la web:** pon la URL de la API en `VITE_DATUM_API_URL` y vuelve a compilarla.

### 8. El primer plano

- **Desde la web:** «Subir plano». El plano es privado de quien lo sube y se puede compartir con otros usuarios.
- **Por lotes, desde la CLI:** `python -m vellum ingesta upload <carpeta>` y `python -m vellum ingesta register`. Lo que se
  carga así nace como **ejemplo** (lo ve todo usuario de tu instalación). Para hacerlo privado:
  `python -m vellum ingesta access --plan <fichero> --set PRIVATE --owner <correo>`.

El worker lo lleva solo hasta el IFC. Para seguirlo, `python -m vellum worker estado` y `python -m vellum ifc status`,
o la web.

### Qué es tuyo y no entra en git

El repositorio no contiene claves, URL de proyectos ni nombres de despliegue: todo sale del entorno. Lo que identifica
tu instalación vive en ficheros que `.gitignore` ya excluye, o en los paneles de tus proveedores:

| Fichero o sitio | Qué guarda |
|---|---|
| `.env` | Claves de Supabase, contraseña de la base, tokens y claves de modelos |
| `apps/web/.env.local` | La URL y la clave pública de Supabase para la web en local |
| `supabase/.temp/` | El proyecto de Supabase enlazado con `supabase link` |
| `.vercel/` (en `apps/web` o en la carpeta de la API) | Los identificadores de tu proyecto y tu equipo de Vercel |
| `data/`, `*.pdf`, `*.xlsx`… | Planos y datos de clientes |
| Variables de tu contenedor y de tus proyectos de Vercel | Lo mismo que el `.env`, en producción |

Dónde va cada secreto:

| Secreto | Lo usa | Nunca en |
|---|---|---|
| `SUPABASE_SECRET_KEY` (se salta RLS) | Worker, CLI y API de Datum | La web ni git |
| Contraseña de la base (`DATABASE_URL`) | Worker, CLI y API de Datum | La web ni git |
| `SUPABASE_PUBLISHABLE_KEY` | La web (es pública; la protegen las políticas RLS) | — |
| `ANTHROPIC_API_KEY` o `VERCEL_AI_GATEWAY` | API de Datum y el juez de la fase 03 | La web ni git |
| `VERCEL_TOKEN`, `SUPABASE_ACCESS_TOKEN` | Tu máquina, para desplegar | Git y los servidores |

### Modelos de IA y coste

El camino del PDF al IFC publicado no llama a ningún modelo de pago: el worker no usa IA. Solo llaman a un modelo, con
tu clave y cuando lo actives:

| Qué | Cómo se activa |
|---|---|
| Datum, el chat | Desplegando su API (paso 7) |
| Juez de la fase 03: segunda opinión en casos dudosos, que solo puede elegir entre valores ya leídos | `python -m vellum inferencia run --juez` |
| Clasificación con LLM y lectura de tablas con visión en la ingesta | `python -m vellum ingesta classify --llm` y `ingesta preprocess --vision haiku` |
| OCR de Azure Document Intelligence en lugar de Tesseract | `--ocr azure`, con `AZURE_DI_ENDPOINT` y `AZURE_DI_KEY` |

## Estado y límites

Vellum lleva un GA del PDF al IFC publicado sin pasos a mano, con casi 900 tests y CI en cada pull request. Las familias
que modela el motor son:
- recipientes verticales, columnas y tanques;
- horizontales e intercambiadores;
- máquinas;
- una caja genérica para lo demás.

Conviene saber qué garantiza cada control:

| Control | Qué garantiza | Qué no |
|---|---|---|
| G08 · esquema | El IFC es válido: unidades, jerarquía, GUID deterministas, un puerto por boquilla, traza en cada pieza | Que el equipo sea el del plano |
| G09 · IDS | Están el TAG, los datos de diseño, las boquillas, los puertos y la traza | Que los valores sean correctos |
| G10 · geometría | La malla del IFC coincide con el modelo del que salió: el motor construye lo que se le pide | Que el modelo sea fiel al plano |
| G11 · referencia | El IFC se parece a un IFC de referencia del mismo equipo | — |

- **G11 solo sirve para medir el programa.** En producción no existe un IFC de referencia: si lo hubiera, no harían
  falta ni el plano ni Vellum. G11 es útil durante el desarrollo, con planos cuya respuesta se conoce, como los planos
  sintéticos generados con su verdad. Sin referencia, G11 queda `SKIPPED` y no bloquea la publicación.
- **Falta una puerta que compare el modelo con el propio plano.** Hoy un modelo mal interpretado puede salir VALIDATED.
  En la primera medición con una columna sintética de dos diámetros (29-nov-2026), el modelo salió con el doble de
  TL-TL y G11 en 23/100, y aun así pasó G08, G09 y G10. La referencia que sí existe siempre es el plano, que es
  redundante. Las comprobaciones previstas:
  - **Texto con texto:** la cota TL-TL con la cadena de tramos, la tabla de boquillas con los rótulos del alzado, la
    capacidad declarada con el volumen del modelo.
  - **Texto con dibujo:** el plano está a escala, así que las cotas se pueden comprobar midiendo los vectores del
    dibujo.
  - **Reproyección:** dibujar el modelo en 2D a la escala del plano y superponerlo a los vectores del plano.
- **Las reglas de inferencia salieron de pocos planos reales**, unos diez de un mismo estilo. Varias deciden por la
  familia del equipo o por un valor típico y no por la convención que declara el plano: desde dónde se mide la
  proyección, la altura del faldón escrita, un segundo diámetro. Fallan en cuanto el plano viene de otra empresa. El
  criterio es que lo escrito en el plano mande siempre sobre cualquier valor típico, y medir cada cambio con planos
  que no se usaron para diseñarlo.

## Desarrollo

```bash
make install       # entorno con todos los extras
make ci            # lo mismo que el CI sin Docker: lint, tests de Python, Edge Functions y build de la web
make test-db       # los pgTAP de supabase/tests (antes: supabase db start)
```

El CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) corre en cada pull request con un Postgres desechable;
no usa secretos ni llama a modelos.

| Carpeta | Qué hay |
|---|---|
| `src/vellum/` | Una carpeta por fase (`fase01_ingesta` … `fase06_revision`) y `core/`: contrato de datos, normas (bridas, tuberías, fondos, materiales), almacén y orquestador |
| `supabase/` | Migraciones, la Edge Function, tests pgTAP y `config.toml` para el stack local |
| `apps/web/` | La web |
| `apps/datum-api/` | Empaquetado de la API de Datum para Vercel |
| `infra/` | Imagen del worker |
| `contracts/` | JSON Schema del modelo y ejemplos |
| `examples/` | Muestras sintéticas |
| `bench/` | Líneas base de medición |
| `docs/` | Una página por fase, el orquestador y el esquema de la base ([índice](docs/README.md)) |

Reglas del repositorio:
- Una rama por trabajo; nada directo a `main`.
- Los planos, los datos de clientes y los secretos no entran nunca en git.
- Una migración ya aplicada no se edita: se añade otra.

## Licencia

Vellum es software libre con licencia [MIT](LICENSE): puedes usarlo, modificarlo y desplegarlo en tu empresa, también
con fines comerciales, manteniendo el aviso de copyright.

Algunas dependencias tienen licencias propias, y conviene revisarlas antes de desplegar:

| Dependencia | Licencia | Dónde entra |
|---|---|---|
| [PyMuPDF](https://pymupdf.readthedocs.io/) | AGPL-3.0 o licencia comercial de Artifex | Ingesta y la imagen del worker. Si la AGPL no encaja en tu empresa, necesitas la licencia comercial |
| ifcopenshell, ifctester, ifcdiff | LGPL-3.0 | Motor IFC, validación y diferencias entre revisiones |
| psycopg | LGPL-3.0 | Conexión con Postgres |
| web-ifc | MPL-2.0 | Visor 3D de la web |

El resto (pydantic, numpy, trimesh, shapely, FastAPI, three.js, pdf.js, React…) son MIT, BSD o Apache-2.0.

## Origen

Vellum es la continuación de GA2MODEL, el proyecto del reto TC03 del IndesIAHack 2026. Allí corría sobre
Databricks; aquí sobre Supabase, con el código migrado fase a fase y con tests de paridad contra el original.

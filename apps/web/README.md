# apps/web

Dashboard de Vellum (Vite + React + TypeScript): gestor de planos y revisiones, visor 3D de IFC, comparación de
revisiones, evidencia de cada dato en el plano y el chat de Datum. Es un sitio estático: se sirve desde cualquier hosting (Vercel, Netlify, S3 + CloudFront, nginx…).

No tiene servidor propio; todo sale de Supabase y, para el chat, de la API de Datum:

| Qué | De dónde sale | Código |
|---|---|---|
| Entrar | Supabase Auth (contraseña, enlace por correo o crear cuenta) | `src/auth/Acceso.tsx` |
| Equipos, planos y revisiones | `equipment` y `documents`, con RLS: cada usuario ve sus planos (migración sec) | `src/datos/catalogo.ts` |
| Progreso del pipeline | `extractions`, `validated_extractions`, `ifc_artifacts`, `ifc_models` (el progreso sale de lo que ya han escrito las fases, no de la cola `ops.jobs`) | `src/datos/catalogo.ts` |
| «Lo que ha leído el pipeline» | `validated_extractions` + las lecturas de `extractions` | `src/datos/extraccion.ts` |
| PDF de un plano, IFC del visor | URL firmada de Storage (buckets `documents` e `ifc`) | `src/datos/ficheros.ts` |
| Subir revisión, subir plano | Edge Function `documents-upload` + subida firmada a Storage | `src/datos/altas.ts` |
| Datum (chat) | Su API (`src/vellum/fase06_revision/api`) en `VITE_DATUM_API_URL` | `src/chat/sse.ts` |

La web solo lleva la clave pública: no escribe en ninguna tabla. Lo que ve lo deciden las políticas RLS y la de Storage
(`sec.puede_ver_fichero`); lo que sube pasa por la Edge Function, que comprueba si puedes escribir en el plano.

## En local

```bash
cd apps/web
cp .env.example .env.local      # VITE_SUPABASE_URL y VITE_SUPABASE_PUBLISHABLE_KEY del proyecto (o del local)
npm ci
npm run dev                     # http://localhost:5173
```

Contra un Supabase local (`supabase start` en la raíz del repo): `VITE_SUPABASE_URL=http://127.0.0.1:54321` y la
clave `Publishable` que imprime `supabase status`. Las subidas necesitan además `supabase functions serve`.

`npm run build` comprueba los tipos y deja el sitio en `dist/`.

## En producción

Las variables `VITE_*` se fijan al compilar: ponlas en `.env.local` (o en el entorno del build), ejecuta `npm run
build` y sirve `dist/` desde tu hosting, redirigiendo las rutas desconocidas a `index.html` (es una SPA). En
Supabase, Authentication → URL Configuration: la URL de la web como Site URL y en Redirect URLs.

### En Vercel

Un proyecto de Vercel en tu cuenta, contra tu proyecto de Supabase:

- Variables del proyecto (Production, Preview y Development): `VITE_SUPABASE_URL` y `VITE_SUPABASE_PUBLISHABLE_KEY`;
  y la URL de la API de Datum en `VITE_DATUM_API_URL`. Son públicas: Vite las mete en el JavaScript.
- Supabase, Authentication → URL Configuration: esa URL como Site URL, y en Redirect URLs junto a
  `http://localhost:5173/**` (enlace por correo y confirmación de cuenta).
- Supabase: migraciones aplicadas (`make db-push`) y Edge Function desplegada (`supabase functions deploy documents-upload`).

Con la CLI, desde esta carpeta (sube `apps/web`, sin lo que lista `.vercelignore`, y Vercel instala y compila):

```bash
cd apps/web
vercel link --project vellum [--scope <equipo>]              # una vez: deja .vercel/ (no va a git)
vercel deploy --prod                                         # con VERCEL_TOKEN del .env: añade --token "$VERCEL_TOKEN"
```

O, para desplegar solo al hacer push, conectar el repo (Project Settings → Git) y poner **Root Directory =
`apps/web`**; `vercel.json` ya fija Vite, `npm ci`, `npm run build` y `dist/`.

## Dependencias

- **Datum** necesita su API desplegada (`apps/datum-api`; ver `docs/fases/06-revision.md`) y su URL en `VITE_DATUM_API_URL`; sin ella, el chat se abre y avisa. Rutas `/api/chat*` con `Authorization: Bearer <JWT de
  Supabase>`; los PDF adjuntos suben directo a Storage con la URL firmada que da la API.
- **Procesado de lo subido**: lo hace el worker (cola `ops.jobs`, ver [`docs/orquestador.md`](../../docs/orquestador.md#worker)).
  Sin un worker en marcha contra el proyecto, un documento subido se queda en `UPLOADED`.

# infra

Despliegue del worker Python: la cola `ops.jobs` y las fases 01 → 06 encadenadas, de un PDF subido desde la web a su
IFC en `ifc_models` (ver [`docs/orquestador.md`](../docs/orquestador.md#worker)).

| Fichero | Qué es |
|---|---|
| `worker.Dockerfile` | Imagen con Python 3.12, Tesseract (español e inglés), PyMuPDF e ifcopenshell. Arranca `python -m vellum worker run` |
| `../.dockerignore` | Deja fuera `.env`, `data/`, los PDF y lo que no es del worker |

## Construir y probar

```bash
docker build -f infra/worker.Dockerfile -t vellum-worker .
docker run --rm --env-file .env vellum-worker worker estado        # ¿llega a la base y está la migración ops?
docker run --rm --env-file .env vellum-worker worker run --una-vez # una pasada y sale
docker run -d --restart unless-stopped --env-file .env --name vellum-worker vellum-worker   # en marcha
```

## Variables

| Variable | Para qué |
|---|---|
| `DATABASE_URL` | Postgres de Supabase. Mejor el pooler en **modo sesión** o la conexión directa: en modo transacción no se pueden escuchar los avisos (`LISTEN`) y el worker solo planifica por tiempo |
| `SUPABASE_URL`, `SUPABASE_SECRET_KEY` | Storage: bajar los PDF y subir páginas, JSON e IFC |
| `VELLUM_WORKER_OCR` | `tesseract` (por defecto) · `auto` · `azure` (con `AZURE_DI_ENDPOINT` y `AZURE_DI_KEY`) · `none` |
| `VELLUM_WORKER_ETAPAS` | Solo algunas etapas, separadas por comas (p. ej. `EXTRACT,INFER,IFC` en un segundo worker sin OCR) |
| `VELLUM_WORKER_INTERVALO` | Segundos entre planificaciones cuando no llegan avisos (30) |
| `VELLUM_WORKER_PROCESOS` | Procesos del preprocesado (2) |
| `VELLUM_WORKER_NOMBRE` | Quién reserva las órdenes (por defecto, máquina-pid) |

Antes del primer arranque, la migración `supabase/migrations/20261129200000_ops.sql` tiene que estar aplicada en el
proyecto (`make db-push`). El worker no necesita puertos abiertos ni claves de modelos.

## Dónde correrlo

Cualquier sitio que mantenga un contenedor encendido: un VPS con Docker, Fly.io, Railway, Render (background worker) o
Google Cloud Run con instancias mínimas a 1. No vale una función serverless: el preprocesado de un plano escaneado
puede tardar minutos. Se pueden levantar varios a la vez: las reservas no se pisan y un equipo nunca se procesa en dos
workers a la vez. Si un worker muere a mitad de una orden, la reserva caduca (15 min) y otro la retoma.

Memoria: el preprocesado de un A0 escaneado a 300 ppp con 2 procesos pide del orden de 2 GB.

# Vellum

**Un IFC que sabe de dónde viene.**

Vellum convierte planos GA en PDF en un IFC4 trazable: cada dimensión, boquilla y dato de diseño del modelo apunta
a la página, la caja y las palabras del plano de donde sale, con su unidad y su confianza.

Es la continuación de GA2MODEL (IndesIAHack 2026, reto TC03), ahora sobre **Supabase** (Postgres, Storage y Edge
Functions) en lugar de Databricks.

> Repo en preparación. El código se migra fase a fase desde hack-tc03; el README completo llega al final.
>
> | Fase | Estado |
> |---|---|
> | 01 · Ingesta | Migrada: [`docs/fases/01-ingesta.md`](docs/fases/01-ingesta.md) (`python -m vellum ingesta …`) |
> | 02 · Extracción | Migrada: [`docs/fases/02-extraccion.md`](docs/fases/02-extraccion.md) (`python -m vellum extraccion …`) |
> | 03 · Inferencia | Migrada: [`docs/fases/03-inferencia.md`](docs/fases/03-inferencia.md) (`python -m vellum inferencia …`) |
> | 04 · Motor IFC | Migrada: [`docs/fases/04-motor-ifc.md`](docs/fases/04-motor-ifc.md) |
> | 05 · Validación IFC | Migrada (G08–G11 y publicación): [`docs/fases/05-validacion-ifc.md`](docs/fases/05-validacion-ifc.md) |
> | 06 · Revisión | Delta migrado (`python -m vellum revision …`); Datum entero: consulta, modificaciones, adjuntos y la API de la web (`python -m vellum datum …`, `apps/datum-api`); sin MCP: [`docs/fases/06-revision.md`](docs/fases/06-revision.md) |
> | Orquestador | Tramo IFC 04 → 06 hasta `ifc_models` (`python -m vellum ifc …`) y el **worker**: cola `ops.jobs` y las fases 01 → 06 encadenadas, del PDF subido al IFC publicado (`python -m vellum worker …`, imagen en [`infra/`](infra/README.md)): [`docs/orquestador.md`](docs/orquestador.md) |
> | CLI de ficheros | `python -m vellum ficheros …`: las fases sobre JSON e IFC en disco, sin almacén (la de `ga2model/cli.py`): [`docs/ficheros.md`](docs/ficheros.md) |
> | Web (dashboard) | Migrada: [`apps/web`](apps/web/README.md), para Vercel, contra Supabase (Auth, RLS, Storage y la Edge Function `documents-upload`). El chat habla con la API de Datum (`VITE_DATUM_API_URL`) |

## Configuración

```bash
cp .env.example .env   # y rellena los valores de tu proyecto de Supabase: cada variable dice de dónde sale
```

Los datos de los planos (PDF, Excel, CSV…) y los secretos no entran nunca en git.

## Comprobaciones

`make ci` hace en local lo mismo que el CI sin Docker: lint, tests de Python, Edge Functions (Deno) y build de la
web. `make test-db` pasa los pgTAP de `supabase/tests` (antes, `supabase db start`). En GitHub lo corre
[`.github/workflows/ci.yml`](.github/workflows/ci.yml) en cada pull request y en `main`, con un Postgres desechable
para los tests que lo necesitan; no usa secretos ni llama a modelos.

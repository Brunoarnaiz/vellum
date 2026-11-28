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
> | 04 a 06, Jobs y orquestador | Pendientes |

## Configuración

```bash
cp .env.example .env   # y rellena los valores de tu proyecto de Supabase: cada variable dice de dónde sale
```

Los datos de los planos (PDF, Excel, CSV…) y los secretos no entran nunca en git.

# Vellum

**Un IFC que sabe de dónde viene.**

Vellum convierte planos GA en PDF en un IFC4 trazable: cada dimensión, boquilla y dato de diseño del modelo apunta
a la página, la caja y las palabras del plano de donde sale, con su unidad y su confianza.

Es la continuación de GA2MODEL (IndesIAHack 2026, reto TC03), ahora sobre **Supabase** (Postgres, Storage y Edge
Functions) en lugar de Databricks.

> Repo en preparación. La estructura de carpetas, el README completo y la migración del código llegan en los
> siguientes commits.

## Configuración

```bash
cp .env.example .env   # y rellena los valores de tu proyecto de Supabase: cada variable dice de dónde sale
```

Los datos de los planos (PDF, Excel, CSV…) y los secretos no entran nunca en git.

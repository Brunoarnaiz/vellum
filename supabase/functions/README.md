# Edge Functions

Deno/TypeScript. Hacen lo que necesita la clave secreta y llega desde el navegador; el trabajo pesado (PDF, OCR, IFC)
lo hace el worker Python (`src/vellum/core/orquestador/worker`).

| Función | Qué hace |
|---|---|
| [`documents-upload/`](documents-upload/README.md) | «Subir revisión» y «Subir plano» de la web: planifica, da la subida firmada a Storage, comprueba el SHA-256 y registra el documento con su acceso (`registrar_subida`). El documento nuevo despierta al worker |
| [`_shared/`](_shared/README.md) | Cliente de Supabase, CORS, autenticación y la planificación de subidas (port de la fase 01) |

Supabase les da sola la URL y las claves del proyecto: no hay secretos que configurar.

## Desplegar y desarrollar

```bash
supabase functions deploy documents-upload      # en tu proyecto enlazado (supabase link)

cd supabase/functions
deno task check                 # tipos
deno task test                  # tests de _shared (planos_test.ts)
supabase functions serve        # en local, con `supabase start` corriendo
```

La planificación de `documents-upload` es un port de `src/vellum/fase01_ingesta/revisiones.py` y `nombres.py`:
`tests/fase01_ingesta/test_paridad_web.py` compara las dos (necesita Deno). Si cambia una, hay que cambiar la otra.

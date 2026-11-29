# Edge Functions

Deno/TypeScript. Hacen lo que necesita un secreto o una entrada desde fuera; el trabajo pesado (PDF, OCR, IFC) lo
hace el worker Python (`src/vellum/core/orquestador`).

| Función | Qué hace |
|---|---|
| `documents-upload/` | «Subir revisión» y «subir plano» de la web: planifica, da la subida firmada a Storage, comprueba el SHA-256 y registra el documento (`registrar_subida`). **Hecha** |
| `review-apply/` | «Aplicar» desde la pantalla de revisión: guarda el cambio auditado y pide recompilar el IFC. *Diseñada, sin código*: hoy el «Aplicar» del chat va por la API de Datum |
| `events-dispatch/` | Lee la bandeja de salida de eventos y la reparte a CRM y correo. *Diseñada, sin código* |
| `crm-webhook/` | Entradas desde el CRM de la empresa (proyectos, equipos). *Diseñada, sin código* |
| `email-inbound/` | Planos que llegan por correo → documento nuevo. *Diseñada, sin código* |
| `api-v1/` | API para integradores, con clave por empresa. *Diseñada, sin código* |
| `_shared/` | Cliente de Supabase, CORS, auth y errores (`supabase.ts`, `cors.ts`); ids y planos, port de fase01_ingesta (`ids.ts`, `planos.ts`). Los conectores de CRM y correo (`crm/`, `email/`) están diseñados, sin código |

Las que pone «diseñada, sin código» tienen solo un README con su contrato; las tablas que van a usar ya están en la
migración `20261129150000_crm_correo.sql`.

El correo saldrá siempre por API HTTP (Resend, Microsoft Graph, Gmail): las Edge Functions no pueden abrir SMTP.

## Desarrollo

```bash
cd supabase/functions
deno task check                 # tipos
deno task test                  # tests de _shared (planos_test.ts)
supabase functions serve        # en local, con `supabase start` corriendo
supabase functions deploy documents-upload
```

La planificación de `documents-upload` es un port de `src/vellum/fase01_ingesta/revisiones.py` y `nombres.py`:
`tests/fase01_ingesta/test_paridad_web.py` compara las dos (necesita Deno). Si cambia una, hay que cambiar la otra.

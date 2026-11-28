# Edge Functions

Deno/TypeScript. Hacen lo que necesita un secreto o una entrada desde fuera; el trabajo pesado (PDF, OCR, IFC) lo
hace el worker Python (`src/vellum/core/orquestador`).

| Función | Qué hace |
|---|---|
| `documents-upload/` | Da una URL firmada de subida, da de alta el documento y lo encola |
| `review-apply/` | «Aplicar» del ingeniero: guarda el cambio auditado y pide recompilar el IFC |
| `events-dispatch/` | Lee la bandeja de salida de eventos y la reparte a CRM y correo |
| `crm-webhook/` | Entradas desde el CRM de la empresa (proyectos, equipos) |
| `email-inbound/` | Planos que llegan por correo → documento nuevo |
| `api-v1/` | API para integradores, con clave por empresa |
| `_shared/` | Cliente de Supabase, CORS, auth, errores y tipos del contrato; conectores de CRM y correo |

El correo sale siempre por API HTTP (Resend, Microsoft Graph, Gmail): las Edge Functions no pueden abrir SMTP.

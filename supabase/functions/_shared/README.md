# _shared

Código común de las Edge Functions: cliente de Supabase, autenticación y errores (`supabase.ts`), CORS (`cors.ts`) y
la planificación de subidas, port de la fase 01 (`ids.ts`, `planos.ts`, con sus tests en `planos_test.ts`).

- `crm/`: conectores de CRM detrás de una interfaz común. *Diseñados, sin código.*
- `email/`: proveedores de correo por HTTP detrás de una interfaz común. *Diseñados, sin código.*

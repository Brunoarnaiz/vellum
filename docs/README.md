# docs

| Documento | Qué cuenta |
|---|---|
| [`../README.md`](../README.md#arquitectura) | Qué es Vellum, cómo encajan Supabase, el worker, la web y la API de Datum, y el estado |
| [`fases/`](fases/) | Una página por fase, de la [01](fases/01-ingesta.md) a la [06](fases/06-revision.md): qué entra, qué sale, comandos y qué cambia respecto a hack-tc03 |
| [`orquestador.md`](orquestador.md) | Cómo se encadenan las fases: el tramo IFC (JSON definitivo → `ifc_models`) y el worker con la cola `ops.jobs` |
| [`ficheros.md`](ficheros.md) | La CLI sobre ficheros, sin almacén: muestras, IFC, la tubería entera, G08–G11, faults, esquemas e inferencia |
| [`base-de-datos.html`](base-de-datos.html) | El flujo: qué fase lee y escribe cada tabla, y las tablas que usa el ingeniero. Se genera desde la base con `python scripts/esquema_html.py`; no se edita a mano |
| [`../supabase/functions/`](../supabase/functions/README.md) | Edge Functions e integraciones con CRM y correo |
| [`../infra/`](../infra/README.md) | El worker en Docker: variables y dónde correrlo |

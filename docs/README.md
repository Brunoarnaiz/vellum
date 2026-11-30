# docs

| Documento | Qué cuenta |
|---|---|
| [`../README.md`](../README.md) | Qué es Vellum, la arquitectura y la instalación en tu infraestructura, paso a paso |
| [`fases/`](fases/) | Una página por fase: [01 · Ingesta](fases/01-ingesta.md), [02 · Extracción](fases/02-extraccion.md), [03 · Inferencia](fases/03-inferencia.md), [04 · Motor IFC](fases/04-motor-ifc.md), [05 · Validación](fases/05-validacion-ifc.md) y [06 · Revisión y Datum](fases/06-revision.md) |
| [`orquestador.md`](orquestador.md) | Cómo se encadenan las fases: el tramo IFC y el worker con la cola `ops.jobs` |
| [`configuracion-empresa.md`](configuracion-empresa.md) | Qué rellenar y ajustar tras la instalación para que Vellum lea bien los planos de tu empresa: TAGs, nombres de fichero, perfiles, vocabulario y reglas |
| [`modelos.md`](modelos.md) | Dónde entran los modelos de lenguaje, cuáles recomendamos para cada agente y cómo controlar el coste |
| [`ficheros.md`](ficheros.md) | La CLI sobre ficheros, sin base de datos: muestras, IFC, la tubería entera, G08–G11, faults, esquemas e inferencia |
| [`base-de-datos.html`](base-de-datos.html) | El mapa de la base: qué agente lee y escribe cada tabla, y las tablas que usa el ingeniero. Se genera con `python scripts/esquema_html.py` |
| [`hoja-de-ruta.md`](hoja-de-ruta.md) | Lo que Vellum todavía no hace |
| [`../infra/`](../infra/README.md) | El worker en Docker: variables y dónde correrlo |
| [`../apps/web/`](../apps/web/README.md) | La web |
| [`../supabase/functions/`](../supabase/functions/README.md) | Edge Functions |

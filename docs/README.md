# docs

| Documento | Qué cuenta |
|---|---|
| [`fases/`](fases) | Una página por fase, de la [01](fases/01-ingesta.md) a la [06](fases/06-revision.md): qué entra, qué sale, dónde lo deja y cómo se ejecuta |
| [`orquestador.md`](orquestador.md) | Cómo se encadenan las fases: el tramo IFC (JSON definitivo → `ifc_models`) y el worker con la cola `ops.jobs` |
| [`ficheros.md`](ficheros.md) | La CLI sobre ficheros, sin almacén: muestras, IFC, la tubería entera, G08–G11, faults, esquemas e inferencia |
| [`base-de-datos.html`](base-de-datos.html) | El flujo: qué fase lee y escribe cada tabla, y las tablas que usa el ingeniero. Se genera desde la base con `python scripts/esquema_html.py`; no se edita a mano |

La instalación en un proyecto propio de Supabase está en el [README de la raíz](../README.md#instalarlo-en-tu-empresa);
el worker, en [`infra/`](../infra/README.md); la web, en [`apps/web`](../apps/web/README.md).

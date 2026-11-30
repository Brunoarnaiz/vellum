# documents-upload

Los botones «subir revisión» y «subir plano» de la web (`apps/web/src/datos/altas.ts`). POST con el JWT del usuario:

| `accion` | Qué hace |
|---|---|
| `plan` | Qué pasará (revisión, clave en Storage, a cuál sustituye, planos parecidos, duplicados). No escribe nada |
| `subir` | Vuelve a planificar con datos frescos y devuelve `{bucket, path, token}`: el navegador sube el fichero directo a Storage |
| `confirmar` | Baja el fichero subido, comprueba tamaño y SHA-256 y lo registra con `public.registrar_subida` (documento, equipo y acceso del plano si son nuevos, linaje de las revisiones) en una transacción |

`tipo: "revision"` con `doc_id` (hace falta poder escribir en el plano: ADMIN, su dueño o un miembro con WRITE) o
`tipo: "plano"` con `tag`, `doc_type` y `rev` (abre un plano propio, PRIVATE de quien lo sube); si ya existe un equipo con ese TAG, hace falta poder escribir en uno de sus planos, como para añadir
una revisión: un plano nuevo nunca da acceso a un equipo ajeno). Siempre `file_name`,
`sha256`, `size` y `page_count`.

Los mensajes nunca hablan de un plano que el usuario no ve: lo visible se lee con su JWT (RLS). El documento queda
`UPLOADED` y su fila despierta al worker (cola `ops.jobs`), que lo preprocesa, lo clasifica y lo lleva hasta el IFC.

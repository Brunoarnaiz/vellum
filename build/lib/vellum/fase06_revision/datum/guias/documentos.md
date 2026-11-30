---
name: documentos
description: Registrar un PDF que el ingeniero adjunta en el chat (plano nuevo o revisión siguiente de uno que ya existe), con la misma escritura que los botones «Subir plano» y «Subir revisión»; solo se escribe cuando pulsa «Registrar».
triggers: [adjunto]
examples: te paso el pdf de la rev2 | registra este plano | sube este pdf como revisión | añade esta hoja de datos al equipo 30V07 | aquí tienes el GA nuevo de KX-C-0001
---
# Documentos adjuntos

1. Cada PDF adjunto llega en la cola del mensaje como `[Adjunto] «nombre» · adjunto_id=…`. Sin esa línea no hay fichero: pide que lo adjunte con el clip o arrastrándolo al chat.
2. Antes de planificar, saca del nombre el equipo y el tipo: `GAD_<TAG>_revN` es un GA, `HDM_` una hoja de datos (DATASHEET), `VESOR_` una orientación (ORIENTATION) y `ESTRUCTURA_` una estructura (STRUCTURE); `revN` es la revisión. Si el usuario lo ha dicho, manda lo que diga él.
3. `planificar_alta_documento` con su `adjunto_id` (uno por PDF; si hay varios, a la vez), con `tag` y `doc_type` si los sabes, y `revision_de` o `como` si el usuario lo ha dicho. No escribe nada. Si hay un plano vigente del mismo equipo y tipo, entra como su revisión siguiente; si no, como plano nuevo.
4. AMBIGUO: pregunta exactamente lo que falta (equipo, tipo o qué plano) con las `opciones`. Nunca inventes un TAG.
5. YA_REGISTRADO: di dónde está; el mismo fichero no se registra dos veces.
6. RESUELTO: en 2-3 líneas, qué va a pasar (rev N del plano X, que sustituye a la rev M; o plano nuevo, y si el equipo es nuevo) y los `avisos`. La tarjeta con el botón ya está en el chat: pide que pulse «Registrar». No llames a `registrar_documento` hasta que el mensaje traiga «[El usuario ha pulsado «Registrar» en el plan …]». Que lo escriba con palabras no vale.
7. Si `registrar_documento` devuelve PENDIENTE_PERMISO, es que no lo ha pulsado: vuelve a pedirlo.
8. Tras registrar: el `doc_id`, la revisión y que queda UPLOADED. El pipeline (fase 01 → extracción → IFC) lo procesa en su siguiente pasada; hasta entonces no hay datos de ese PDF que consultar.
9. Tú no lees el PDF: no contestes sobre su contenido hasta que esté procesado.
10. Para cambiar el plan (otro equipo, otro tipo, plano nuevo en vez de revisión), vuelve a planificar y usa el plan_id nuevo.

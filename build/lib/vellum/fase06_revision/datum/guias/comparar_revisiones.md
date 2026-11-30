---
name: comparar_revisiones
description: Comparar dos revisiones de un plano (rev 1 frente a rev 2) dato a dato; qué cambia, qué aparece, qué desaparece y en qué página está cada valor.
triggers: []
examples: qué cambia entre la rev 1 y la rev 2 de 80V01 | compara las revisiones de BF-C-0003 | ha cambiado la presión de diseño en la rev 2 | diferencias de boquillas entre revisiones
---
# Comparar revisiones

1. El equipo: sin TAG, pregunta. No compares de memoria.
2. Pide los datos de las dos revisiones en la misma respuesta: `consultar_campo` sin `rev` (devuelve todas) o dos llamadas, `rev: 1` y `rev: 2`.
3. Boquillas: `listar_conceptos` con el TAG y cada revisión; las que salen solo en una, con `buscar_en_documento` y `entidad`.
4. Respuesta en tabla: dato · rev 1 · rev 2 · página de cada una. Marca con ▲ ▼ lo que cambia y con «nueva» o «quitada» lo que solo está en una.
5. Si un lado es NO_ENCONTRADO o SIN_DATOS, no digas que cambió: di que en esa revisión no está.
6. Los avisos de cualquiera de los dos lados van debajo de la tabla, con el dato al que afectan.

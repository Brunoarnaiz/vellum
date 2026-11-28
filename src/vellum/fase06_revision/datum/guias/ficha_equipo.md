---
name: ficha_equipo
description: Ficha resumida de un equipo; dimensiones, condiciones de diseño, soporte, pesos y boquillas, con la página de cada dato.
triggers: [pantalla]
examples: dame la ficha de 80V01 | resúmeme BF-C-0003 | qué sabes del recipiente BU-V-110 | datos principales de la columna BW-C-0001
---
# Ficha de equipo

1. `listar_conceptos` con el TAG para saber qué hay.
2. Pide los grupos a la vez (varias `consultar_campo` en la misma respuesta): dimensiones (diámetro interior, longitud entre tangentes, espesores), diseño (presión y temperatura de diseño, MAWP, prueba), soporte, pesos.
3. Boquillas: cuántas hay y una tabla corta (marca · servicio · DN · orientación).
4. Formato: secciones cortas con viñetas; cada valor con unidad, revisión y página. Lo que no esté, «no consta», sin inventar.
5. Avisos al final, agrupados.

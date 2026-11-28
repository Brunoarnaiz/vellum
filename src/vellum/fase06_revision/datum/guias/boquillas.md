---
name: boquillas
description: Boquillas de un equipo; buscarlas por servicio o por marca y dar tamaño, rating, cara, elevación y orientación.
triggers: []
examples: qué boquilla es la entrada de alimentación de 30V07 | dime la orientación de la N3 | qué rating tiene el venteo | lista las boquillas de KX-C-0001
---
# Boquillas

- Por servicio («la de alimentación», «el venteo»): `buscar_boquilla_por_servicio`. Entrada y salida no son lo mismo: si no se distingue, pregunta.
- Por marca («la N3»): `consultar_campo` con `entidad`. «La boquilla 3» no elige entre N3 y N3A: si la herramienta dice AMBIGUO, pregunta.
- Fila entera de su tabla (material, schedule, junta): `buscar_en_documento` con `entidad`.
- Varias boquillas: tabla con marca · servicio · DN/NPS · rating · cara · elevación · orientación, y la página.
- Una marca que no existe se dice; no contestes con otra parecida.

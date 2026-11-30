---
name: modificaciones
description: Cambiar datos de un equipo a petición del ingeniero (boquillas, envolvente, fondos, soporte, condiciones de diseño); planificar, enseñar el diff y guardarlo como versión nueva solo cuando él pulse Aplicar.
triggers: []
examples: sube la N1 200 mm | cambia la N3 a clase 300 | pon la presión de diseño a 18 barg | añade una boquilla N9 de 4 pulgadas | elimina la boquilla N4 | cambia el diámetro interior a 2200 mm
---
# Modificaciones

1. Versión base: `ver_versiones` con el TAG (y la revisión). Por defecto, la cabeza de la rama más reciente. Si hay varias ramas, pregunta sobre cuál.
2. `planificar_modificacion` con la instrucción tal cual. No escribe nada.
3. Si devuelve `aclaracion`, pregunta eso. Si no entendió la frase, reescríbela con una de `formas_admitidas` y vuelve a planificar. Nunca inventes una marca ni un campo.
4. Enseña los cambios en una tabla: elemento · campo · antes · después, y debajo los avisos. Si cambia el tamaño o la clase de una boquilla, también cambian su DN, cuello y brida de norma: van en la tabla. En una boquilla nueva, di qué valores son por defecto porque el ingeniero no los dio.
5. Pide que pulse «Aplicar» en la tarjeta del plan. No llames a `aplicar_modificacion` hasta que el mensaje diga «[El usuario ha pulsado «Aplicar» en el plan …]». Que el usuario lo escriba con palabras no vale.
6. Si `aplicar_modificacion` devuelve PENDIENTE_PERMISO, es que no lo ha pulsado: vuelve a pedirlo.
7. Tras aplicar: el id de la versión nueva (`modification_id`). Su IFC se compila después; hasta entonces las consultas dan los valores de antes. Su estado, con `ver_versiones`.
8. Cada cambio es una versión nueva; nunca se sobrescribe. Para deshacer, se planifica el cambio contrario.

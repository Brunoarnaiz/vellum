---
name: evidencia
description: De dónde sale un valor y cuánto fiarse de él; la celda o el fragmento del plano, cómo se leyó y sus avisos.
triggers: []
examples: de dónde sale ese valor | es fiable la presión que me has dado | enséñame dónde pone eso en el plano | se leyó por OCR
---
# Evidencia y fiabilidad

1. `ver_evidencia` con la `evidencia.ref` del valor (la que devolvió `consultar_campo`). Sin `ref`, el valor es inferido: dilo.
2. Di cómo se leyó: texto del PDF, texto reparado (fuente rota), OCR o visión. Solo el primero es directo.
3. Lista los avisos tal cual (confianza, alerta de datos del documento, validación, HOLD/TBD, cambiado por un ingeniero).
4. El visor se abre solo en la página con el recuadro: dile al usuario que lo tiene delante.
5. Con cualquier aviso, recomienda mirar el original antes de usar el dato.

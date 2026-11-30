# Modelos

Vellum lleva un plano del PDF al IFC publicado **sin llamar a ningún modelo de lenguaje**: la extracción, la
inferencia, el motor IFC, los controles G08–G11 y el worker son deterministas. Los modelos entran solo en cuatro
puntos, todos opcionales, y ninguno escribe un número que no esté leído del plano.

## Recomendación por agente

| Agente | Qué hace con el modelo | Recomendado | Por qué | Cómo se elige |
|---|---|---|---|---|
| Tablas con visión (fase 01) | Transcribe celda a celda las tablas de los planos escaneados; la rejilla de líneas del plano decide cuántas celdas hay y la respuesta solo se acepta si cuadra | **Haiku**, con **Sonnet** de reserva automática | A 300 ppp Haiku lee las tablas igual que Sonnet y cuesta unas 15 veces menos; Sonnet solo entra cuando la respuesta de Haiku no cuadra o la tabla es demasiado ancha | `python -m vellum ingesta preprocess --vision haiku` (también `ingesta run --vision haiku`) |
| Clasificación con LLM (fase 01) | Propone las etiquetas del equipo y del documento con un resumen de la evidencia y la miniatura del GA, citando de dónde sale cada una; se suma a las reglas | **Sonnet** | Una etiqueta de equipo equivocada se arrastra a la extracción, la inferencia y el IFC: aquí compensa el modelo más fino | `classify --llm --model sonnet` o `VELLUM_LLM_MODEL=sonnet` |
| Juez (fase 03) | Segunda opinión en los casos dudosos: lecturas en conflicto, inferencias débiles, OCR con confianza baja. Elige entre candidatos ya leídos o manda el caso al ingeniero; nunca propone un valor | **Opus** (el de por defecto) | Pocas llamadas por equipo, guardadas en caché, y es justo donde un razonamiento cuidadoso evita una pregunta al ingeniero. Sonnet es la alternativa económica | `inferencia run --juez [--juez-modelo opus]` o `VELLUM_JUEZ_MODELO` |
| Datum: consultas | Responde con el valor exacto del modelo y su evidencia en el plano | **Sonnet** por defecto; **Haiku** para búsquedas puntuales de un valor | Sonnet da respuestas técnicas sólidas a coste moderado; Haiku basta para «¿qué brida lleva N3?» | `VELLUM_DATUM_MODELO=sonnet`; cada usuario puede cambiarlo en el chat |
| Datum: modificaciones y comparativas | Planifica cambios auditados del modelo (que recompilan el IFC) y compara revisiones | **Opus** | Son las operaciones que cambian lo que se publica: merece el razonamiento más profundo | Selector de modelo del chat |

> **En las pruebas del proyecto solo se ha usado Haiku** (con `VELLUM_LLM_SONNET=haiku` y `VELLUM_LLM_OPUS=haiku`).
> Las recomendaciones de Sonnet y Opus son las de diseño para producción; conviene validarlas con planos propios
> antes de fijarlas.

## Proveedor y credenciales

Todas las llamadas pasan por `vellum.core.ia`, con el SDK de Anthropic:

| Variable | Proveedor | IDs de los modelos |
|---|---|---|
| `ANTHROPIC_API_KEY` | API de Anthropic (tiene preferencia si está) | `claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5` |
| `VERCEL_AI_GATEWAY` (o `AI_GATEWAY_API_KEY`) | AI Gateway de Vercel | `anthropic/claude-haiku-5.5`, `anthropic/claude-sonnet-5.5`, `anthropic/claude-opus-5.5` |

Los agentes piden **familias** (`haiku`, `sonnet`, `opus`). `VELLUM_LLM_HAIKU`, `VELLUM_LLM_SONNET` y
`VELLUM_LLM_OPUS` cambian el modelo que corresponde a cada familia en todo el sistema: por ejemplo, para fijar una
versión concreta o, en pruebas, `VELLUM_LLM_SONNET=haiku` y `VELLUM_LLM_OPUS=haiku` para no usar más que Haiku.

## Coste y control

- Sin claves de modelos, Vellum funciona entero: lo que se pierde es la visión para tablas escaneadas (quedan con
  el OCR), la clasificación con LLM (quedan las reglas), el juez (los casos dudosos van al ingeniero) y Datum.
- El worker no llama nunca a un modelo. El juez y la clasificación con LLM solo corren cuando se piden en la línea de
  comandos.
- **Datum es el único consumo recurrente**: cada pregunta de cada usuario es una llamada. Pon un presupuesto o
  límite de gasto en la cuenta del proveedor (Anthropic Console o AI Gateway). Cada conversación guarda sus tokens y
  su coste en `datum_sessions` (`cost_usd`), así que se puede auditar por usuario.
- Lo que va al modelo son fragmentos de plano (una tabla recortada, texto de la vista general, los datos del caso
  dudoso o del equipo consultado). Si tu política no permite enviar planos a un proveedor externo, deja las claves
  vacías: el camino del PDF al IFC no lo necesita.

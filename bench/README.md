# bench

Banco de medición: cómo se sabe que un cambio mejora Vellum y no lo empeora.

| | Qué es |
|---|---|
| [`sinteticos/`](sinteticos/README.md) | Planos GA sintéticos en PDF vectorial con la densidad de los de una EPC, generados desde un modelo paramétrico junto con su **verdad** (el valor exacto de cada dato y su caja en la hoja), y un puntuador que mide el pipeline contra ella. Son obra original del proyecto: se pueden redistribuir |
| `inferencia_linea_base.json` | Línea base del backtest «ocultar y predecir» de la capa de inferencia sobre las muestras. `python -m vellum ficheros infer-backtest --check` falla si empeora (también lo comprueban los tests); `--update` la reescribe cuando una mejora se da por buena |

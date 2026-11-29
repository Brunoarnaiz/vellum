# bench

Banco de medición: el scoreboard (mide lo mismo que medía el jurado), sus métricas y los scores de referencia
con los que se compara cada cambio.

Hoy está la línea base de la capa de inferencia, `inferencia_linea_base.json`: el backtest «ocultar y predecir» sobre
las muestras. `python -m vellum ficheros infer-backtest --check` falla si empeora (también lo comprueban los tests);
`--update` la reescribe cuando una mejora se da por buena. El scoreboard aún no está migrado.

Viene de hack-tc03: `ga2model/compare/scoreboard.py`, `metrics.py`, `scores/` y `scripts/bench_judge.py`.

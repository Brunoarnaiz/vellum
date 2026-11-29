# contracts

Contrato JSON entre fases y sus ejemplos.

| Qué | Dónde |
|---|---|
| Capa A (lecturas con cita, fase 02) y capa B (JSON definitivo, fase 03): los dos JSON Schema escritos a mano | `src/vellum/core/contrato/capas/esquemas/` (viajan dentro del paquete: los usa la validación) |
| Ejemplos ficticios de las dos capas (`EJ-…`) | `contracts/ejemplos/` |
| Ejemplos sacados de planos reales | fuera de git, en `data/contratos/reales/` (o `$VELLUM_DATOS/contratos/reales/`) |

Los JSON Schema que salen del código (EquipmentModel, informe de faults, informe de inferencia, delta) están en
`contracts/esquemas/`. Se generan con `python -m vellum ficheros schemas` y no se editan a mano: un test comprueba que
están al día.

Viene de hack-tc03: `contracts/`.

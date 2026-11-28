# Ejemplos del contrato (ficticios)

Equipos inventados (`EJ-…`) para fijar la forma de los dos JSON. **No son datos del reto**, y las cifras se eligieron
para que se puedan comprobar a mano.

| Fichero | Capa | Qué enseña |
|---|---|---|
| `EJ-V-0001_rev1.lecturas.json` | A · lecturas | 57 lecturas de GA, HDM y VESOR con sus datums: notas de convención del plano (`DRAWING`), una cota repetida en GA y VESOR que coincide (N1), un conflicto de ángulo (N3: 270° frente a 265°), una proyección en `HOLD`, presión en kg/cm²(g) y peso con coma decimal |
| `EJ-V-0001_rev1.modelo.json` | B · canónico | Recipiente vertical con faldón: `SHELL`, dos `HEAD` 2:1, `SUPPORT:SKIRT`, boquillas `RADIAL` y `AXIAL`, plataforma circular. Todas las bases de valor (`READ`, `RECONCILED`, `DERIVED`, `STANDARD`, `INFERRED`, `DEFAULT`) y los avisos |
| `EJ-K-0001_rev0.modelo.json` | B · canónico | Compresor en `CARTESIAN`: terminal points con X/Y/Z y dirección, bancada, carcasa cilíndrica, motor, acoplamiento y unidad de aceite. Sus `src` `r:1xx` apuntan a lecturas que no se incluyen |

Los usan los tests del motor IFC (fase 04) y de los controles (fase 05): `EJ-V-0001` recorre la cadena entera
(versión → IFC → G08–G11 → publicación) sobre el almacén local.

Viene de hack-tc03: `contracts/examples/ficticios/` (los de `reales/` salen de planos del reto y no se copian).

Las medidas de norma de los ejemplos (ASME B16.5 y B36.10M) son las de las tablas, redondeadas a 0,1 mm. El
`readings_sha256` de `EJ-V-0001` es el SHA-256 del fichero de lecturas con las claves ordenadas y sin espacios (una
aproximación a JCS, suficiente para el ejemplo).

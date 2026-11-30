# Planos sintéticos con verdad

Planos GA en PDF **vectorial con texto real**, con la densidad de los de una EPC (Técnicas Reunidas como vara de
medir), generados desde un modelo paramétrico. Del mismo modelo salen el plano y su verdad, así que se sabe el valor
exacto de cada dato y la caja de la hoja donde está escrito. Son obra original del proyecto: se pueden publicar con
el repo, a diferencia de los planos del reto o de fabricantes.

No son cajas de ejemplo. La columna `SYN-C-1101` tiene:

- dos diámetros con cono de transición y el primer tramo chapado;
- 27 bandejas más una de chimenea;
- 33 boquillas, con:
  - instrumentos agrupados en la tabla («L1-3-5»);
  - boquillas de fondo descentradas;
  - una salida de fondo con codo que atraviesa el faldón;
  - una boquilla sobre el cono;
  - bocas de hombre con pescante;
- muñones, orejeta de volteo, plataformas «by others», ignifugado y aislamiento;
- un alzado proyectado de verdad (bridas en escorzo, ocultas en trazo discontinuo) y cuatro secciones de orientación;
- la planta del anillo base con 24 pernos;
- siete tablas bilingües con coma decimal y doble unidad, y cajetín con revisiones;
- revisión 2 con cambios reales de ingeniería: N1 de 10" a 12", N7 de 315° a 330°, M3 sube 50 mm, A2 nueva, la
  temperatura de diseño pasa a 175 °C y el tramo superior de 14 a 16 mm, con MAWP, prueba y pesos recalculados.

## Uso

```bash
# 1. generar los PDF, la verdad y el IFC de referencia
PYTHONPATH=src:. .venv/bin/python -m bench.sinteticos generar --out out/sinteticos

# 2. pasar el pipeline en local (sin Supabase)
export PYTHONPATH=src VELLUM_ALMACEN=local:out/sinteticos-almacen
mkdir -p out/sinteticos-entrada && cp -r out/sinteticos/Vessels out/sinteticos-entrada/
.venv/bin/python -m vellum ingesta upload out/sinteticos-entrada
.venv/bin/python -m vellum ingesta register      # `ingesta run` falla hoy en el registro (falta --owner)
.venv/bin/python -m vellum ingesta preprocess --ocr none --workers 1
.venv/bin/python -m vellum ingesta classify
.venv/bin/python -m vellum extraccion run
.venv/bin/python -m vellum extraccion evaluate --truth out/sinteticos/verdad --out out/sinteticos/extraccion.md
.venv/bin/python -m vellum inferencia run
.venv/bin/python -m vellum ifc run

# 3. puntuar el modelo final campo a campo, con G11 frente al IFC de referencia
PYTHONPATH=src:. .venv/bin/python -m bench.sinteticos puntuar --out out/sinteticos \
    --almacen out/sinteticos-almacen --informe out/sinteticos/informe.md
```

Salida de `generar`, con la estructura del dataset del reto para que la ingesta la reconozca:

| Ruta | Qué es |
|---|---|
| `Vessels/<TAG>/GAD_<TAG>_revN.pdf` | El plano. |
| `Vessels/<TAG>/<TAG>.ifc` | IFC de referencia: la verdad de la última revisión compilada con el motor de Vellum. Lo usa G11. |
| `verdad/<TAG>_revN.json` | Verdad en el formato de `vellum extraccion evaluate`. |
| `verdad/<TAG>_revN.modelo.json` | `EquipmentModel` completo. Cada dato escrito en el plano lleva como fuente su caja exacta en puntos PDF. |
| `verdad/<TAG>_revN.faults_esperados.json` | Solo en las variantes con trampas: los faults que el pipeline debería emitir. |

Los PDF no entran en git (`*.pdf` está en `.gitignore`). La fuente es este generador, que es determinista: mismo
código, mismos bytes.

## Cómo está hecho

| Pieza | Qué hace |
|---|---|
| `lienzo/` | Motor de dibujo sobre PyMuPDF: hoja A1 con zonas, plumas ISO 128, tipos de línea, texto TTF incrustado con giro libre, cotas, globos, nubes, tablas con celdas combinadas y cajetín. Registra la caja de cada texto. |
| `modelo.py` | Modelo paramétrico del equipo. Volúmenes, pesos, centro de gravedad, espesor requerido (UG-27), MAWP, prueba (UG-99) y clase mínima de brida salen de `vellum.core.normas`, las mismas tablas que usa el pipeline. |
| `comprobar.py` | Asegura que un plano «limpio» lo es de verdad: sin choques de huellas de boquilla, sin bocas de hombre a la altura de una bandeja, proyecciones que salvan aislamiento y brida, espesores ≥ requerido, clase ≥ mínima. |
| `vistas/` | Alzado proyectado, secciones de orientación, anillo base y tablas al estilo EPC. |
| `plantillas/` | Composición de la hoja. |
| `equipos/` | Los equipos y sus revisiones. |
| `verdad.py` | Las tres verdades descritas arriba. |
| `puntuar.py` | Compara el modelo final del pipeline con la verdad, campo a campo. |

**Fuentes:** Nimbus Sans (URW base35, AGPL con excepción de incrustación) y DejaVu para «℄». Liberation no vale: su
ToUnicode convierte «-» en guion blando y el espacio en espacio duro, y rompería las cotas negativas.

En Debian o Ubuntu: `fonts-urw-base35` y `fonts-dejavu-core`.

## Trampas

`equipos/trampas.py` genera siete variantes de la columna (`SYN-C-1191` … `SYN-C-1197`). Cada una tiene un solo
fallo de ingeniería inyectado y su `faults_esperados.json`:

| Variante | Fallo inyectado |
|---|---|
| T1 | Rating de bridas insuficiente: 17 bar con #150. |
| T2 | Choque de boquillas: N7 metida en la huella de M3. |
| T3 | Boquilla de virola por encima de la tangencia superior. |
| T4 | Rótulo de ángulo que contradice el dibujo: M4 dibujada a 225° y rotulada «135º». |
| T5 | Peso de operación menor que el vacío. |
| T6 | Prueba hidráulica insuficiente. |
| T7 | Brida dentro de la virola. |

Una trampa cuenta como detectada solo si el fault esperado aparece más veces que en el plano limpio.

## Primera medición (29-nov-2026, `main` en c873275)

| | Rev 1 | Rev 2 |
|---|---|---|
| Extracción (`extraccion evaluate`) | tamaño, clase y elevación 33/33; orientación 29/33; Ø, TL-TL y fondos bien | igual (34 boquillas) |
| Modelo final, campos correctos | 221/275 | 227/282 |
| G11 frente al IFC de referencia | FAIL, 22,9 | FAIL, 23,7 |
| Estado del IFC | VALIDATED | VALIDATED |

Trampas detectadas: **1 de 7** (solo `VAL:WEIGHT_ORDER`).

**Envolvente y tramos**
- Dos rótulos «I.D.» (columna de dos diámetros) dan 2 tramos sin longitud: los 5 tramos reales se pierden, la TL
  sale el doble (G11: +27300 mm) y el diámetro +812 mm.
- Con el radio equivocado, las proyecciones de la sección superior («1500», medidas desde el eje) se toman como
  medidas desde la virola: 3022 mm en diez boquillas.

**Datos que el plano escribe y no se usan**
- Faldón: 6000 mm por defecto en vez de 3500 (B.O.B.R. se lee y se descarta).
- Pernos: no se usan «B.C.D. = Ø 3300» ni «n = 24 M42 ANCHOR BOLTS».
- Espesor del fondo superior: se copia el de la virola (22 en vez de 14).
- Datos de diseño: con las etiquetas de una EPC («INTERNAL DESIGN PRESSURE…») no se leen ni la presión de diseño,
  ni la temperatura, ni la MDMT, ni la corrosión. Por eso FLANGE_RATING y TEST_PRESSURE no pueden saltar (T1, T6).
- Prueba hidráulica: se toma la de campo (15,3) en vez de la de taller (17,8).
- Capacidad, peso de prueba y plataformas: nunca llegan al modelo.

**Boquillas**
- N4 (salida por el faldón) y D1 (drenaje de fondo) acaban con ubicación `casing`, la de las máquinas.
- S1 pierde la orientación y el desplazamiento radial.
- M2 sale a 335° en vez de 225°.
- Aparece una marca inventada, «REV1».

**Trampas que se tapan en vez de señalarse**
- T2: `NOZZLE_SPACING` no salta. `NOZ.NUDGE_NO_CLASH` gira M3 (24") de 45° a 60° sin avisar.
- T3: la boquilla por encima de la TL se convierte en boquilla de fondo superior.
- T4: se queda con el rótulo (135°) sin señalar que el dibujo dice 225°.
- T7: la proyección menor que el radio se reinterpreta desde la virola.

**Fallos del resto del pipeline**
- G10 solo compara el IFC con su propio modelo. Un IFC con G11 en 23 sale VALIDATED.
- Todo plano sale con unos 107 `NO_CITATION` mayores: la capa de compatibilidad pierde los `word_ids`.
- `vellum ingesta run` falla en el registro: el `Namespace` no trae `owner`.

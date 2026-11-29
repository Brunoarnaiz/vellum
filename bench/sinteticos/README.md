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

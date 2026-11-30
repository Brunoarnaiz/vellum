"""Marco de hoja con zonas (números arriba y abajo, letras a los lados) y cajetín de estilo EPC."""
from __future__ import annotations

from dataclasses import dataclass, field

from .hoja import FINA, GRUESA, MEDIA, MUY_FINA, NEGRO, Hoja
from .tablas import Celda, tabla

MARGEN = 10.0
FRANJA = 5.0


def marco(h: Hoja, *, columnas=12, filas=9, numeros_desc=True) -> tuple[float, float, float, float]:
    """Dibuja el marco y devuelve el área útil (x0, y0, x1, y1) en mm."""
    x0, y0, x1, y1 = MARGEN, MARGEN, h.ancho - MARGEN, h.alto - MARGEN
    h.rect(x0, y0, x1, y1, grosor=FINA)
    ix0, iy0, ix1, iy1 = x0 + FRANJA, y0 + FRANJA, x1 - FRANJA, y1 - FRANJA
    h.rect(ix0, iy0, ix1, iy1, grosor=GRUESA)
    dx = (ix1 - ix0) / columnas
    for k in range(columnas):
        n = columnas - k if numeros_desc else k + 1
        cx = ix0 + dx * (k + 0.5)
        for yy in (y0 + FRANJA / 2, y1 - FRANJA / 2):
            h.texto(cx, yy, str(n), alto=2.5, ancla="cm")
        if k:
            for a, b in ((y0, iy0), (iy1, y1)):
                h.linea(ix0 + dx * k, a, ix0 + dx * k, b, grosor=MUY_FINA)
    letras = "ABCDEFGHIJKLMNOP"[:filas]
    dy = (iy1 - iy0) / filas
    for k in range(filas):
        s = letras[filas - 1 - k]
        cy = iy0 + dy * (k + 0.5)
        for xx in (x0 + FRANJA / 2, x1 - FRANJA / 2):
            h.texto(xx, cy, s, alto=2.5, ancla="cm")
        if k:
            for a, b in ((x0, ix0), (ix1, x1)):
                h.linea(a, iy0 + dy * k, b, iy0 + dy * k, grosor=MUY_FINA)
    return ix0, iy0, ix1, iy1


@dataclass
class Cajetin:
    denominacion: str
    tag: str
    titulo_doc: str
    numero: str
    rev: str
    escala: str
    hoja_n: str = "1 / 1"
    formato: str = "A1"
    proyecto: str = ""
    cliente: str = ""
    unidad: str = ""
    revisiones: list[tuple[str, str, str, str, str, str]] = field(default_factory=list)  # rev, fecha, desc, dib, rev, apr


def cajetin(h: Hoja, c: Cajetin, x1: float, y1: float, *, ancho=170.0) -> tuple[float, float]:
    """Cajetín anclado en su esquina inferior derecha (x1, y1). Devuelve la esquina superior izquierda."""
    x0 = x1 - ancho
    # bloque de revisiones encima del cajetín principal
    filas_rev = [[Celda("REV.", negrita=True), Celda("DATE / FECHA", negrita=True),
                  Celda("DESCRIPTION / DESCRIPCIÓN", negrita=True), Celda("DRAWN", negrita=True),
                  Celda("CHECKED", negrita=True), Celda("APPROVED", negrita=True)]]
    for r in c.revisiones:
        filas_rev.append([Celda(r[0], etiqueta="rev.letra"), Celda(r[1], etiqueta=f"rev.{r[0]}.fecha"),
                          Celda(r[2], alin="i", etiqueta=f"rev.{r[0]}.desc"), Celda(r[3]), Celda(r[4]), Celda(r[5])])
    anchos_rev = [10, 22, ancho - 10 - 22 - 3 * 18, 18, 18, 18]
    alto_rev = 4.0 * len(filas_rev)
    alto_main = 34.0
    y_rev = y1 - alto_main - alto_rev
    tabla(h, x0, y_rev, anchos_rev, filas_rev, alto_fila=4.0, alto_texto=1.7)
    y0 = y1 - alto_main
    h.rect(x0, y0, x1, y1, grosor=GRUESA)
    # columnas: izquierda (empresa/proyecto), centro (título), derecha (número)
    xa, xb = x0 + 56, x1 - 52
    h.linea(xa, y0, xa, y1, grosor=FINA)
    h.linea(xb, y0, xb, y1, grosor=FINA)
    h.texto(x0 + 3, y0 + 6, "VELLUM SYNTHETIC ENGINEERING", alto=2.3, fuente="narb")
    h.texto(x0 + 3, y0 + 11, "OPEN BENCHMARK DRAWING", alto=1.8)
    h.texto(x0 + 3, y0 + 18, "PROJECT / PROYECTO:", alto=1.6)
    h.texto(x0 + 3, y0 + 22, c.proyecto, alto=2.0, etiqueta="proyecto")
    h.texto(x0 + 3, y0 + 27, "CLIENT / CLIENTE:", alto=1.6)
    h.texto(x0 + 3, y0 + 31, c.cliente, alto=2.0)
    h.texto(xa + 3, y0 + 5, "DENOMINATION / DENOMINACIÓN:", alto=1.6)
    h.texto((xa + xb) / 2, y0 + 11.5, c.denominacion, alto=3.2, ancla="cm", fuente="narb", etiqueta="titulo")
    h.texto((xa + xb) / 2, y0 + 18, c.tag, alto=3.6, ancla="cm", fuente="sanb", etiqueta="tag")
    h.texto((xa + xb) / 2, y0 + 24.5, c.titulo_doc, alto=3.0, ancla="cm", fuente="narb", etiqueta="titulo_doc")
    h.texto(xa + 3, y0 + 31, f"UNIT / UNIDAD: {c.unidad}", alto=1.8)
    # derecha: número, rev, escala, formato, hoja
    for k, yy in enumerate((y0 + 12, y0 + 20, y0 + 27)):
        h.linea(xb, yy, x1, yy, grosor=MUY_FINA)
    h.texto(xb + 2, y0 + 3.5, "DWG No. / Nº PLANO", alto=1.5)
    h.texto((xb + x1) / 2, y0 + 8.5, c.numero, alto=2.8, ancla="cm", fuente="narb", etiqueta="numero")
    h.linea(xb + 26, y0 + 12, xb + 26, y1, grosor=MUY_FINA)
    h.texto(xb + 2, y0 + 14.5, "REV.", alto=1.5)
    h.texto(xb + 13, y0 + 17.8, c.rev, alto=3.0, ancla="cm", fuente="sanb", etiqueta="rev")
    h.texto(xb + 28, y0 + 14.5, "SCALE / ESCALA", alto=1.5)
    h.texto(xb + 39, y0 + 17.8, c.escala, alto=2.6, ancla="cm", etiqueta="escala")
    h.texto(xb + 2, y0 + 22, "SIZE", alto=1.5)
    h.texto(xb + 13, y0 + 25.3, c.formato, alto=2.6, ancla="cm")
    h.texto(xb + 28, y0 + 22, "SHEET / HOJA", alto=1.5)
    h.texto(xb + 39, y0 + 25.3, c.hoja_n, alto=2.6, ancla="cm")
    h.texto(xb + 2, y0 + 31.5, "DIMENSIONS IN mm UNLESS NOTED", alto=1.6)
    return x0, y_rev

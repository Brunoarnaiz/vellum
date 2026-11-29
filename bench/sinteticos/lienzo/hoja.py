"""Hoja de plano en PDF vectorial con texto real (TTF incrustada).

Coordenadas de hoja en mm con origen arriba a la izquierda y la y hacia abajo, como el PDF. Los ángulos van en
grados y en sentido antihorario, como se ven en la hoja (convención CAD). Cada texto escrito queda registrado
con su caja en puntos PDF y una etiqueta opcional: es lo que luego usa la verdad para apuntar a la caja exacta.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

MM = 72.0 / 25.4  # puntos PDF por mm

# Nimbus Sans (URW base35, AGPL con excepción de incrustación) y DejaVu para los símbolos (℄). Liberation no vale:
# su ToUnicode convierte «-» en guion blando (U+00AD) y el espacio en espacio duro, y rompería las cotas negativas.
_FUENTES_SISTEMA = {
    "nar": "/usr/share/fonts/opentype/urw-base35/NimbusSansNarrow-Regular.otf",
    "narb": "/usr/share/fonts/opentype/urw-base35/NimbusSansNarrow-Bold.otf",
    "san": "/usr/share/fonts/opentype/urw-base35/NimbusSans-Regular.otf",
    "sanb": "/usr/share/fonts/opentype/urw-base35/NimbusSans-Bold.otf",
    "dej": "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed.ttf",
}
# Altura de mayúscula / cuerpo de cada familia: el texto de un plano se acota por altura de mayúscula.
_CAP = {"nar": 0.718, "narb": 0.718, "san": 0.718, "sanb": 0.718, "dej": 0.729}

NEGRO = (0.0, 0.0, 0.0)
AZUL = (0.0, 0.18, 0.62)
ROJO = (0.85, 0.05, 0.05)
GRIS = (0.45, 0.45, 0.45)

# Grosores de pluma en mm (ISO 128: 0,5 contorno, 0,25 fino, 0,18 rayado)
GRUESA = 0.5
MEDIA = 0.35
FINA = 0.25
MUY_FINA = 0.18

# Patrones de línea en mm (trazo, hueco, …)
CONTINUA: tuple[float, ...] = ()
OCULTA = (3.0, 1.5)
EJE = (12.0, 1.5, 1.5, 1.5)
FANTASMA = (12.0, 1.5, 1.5, 1.5, 1.5, 1.5)


def fuente_ttf(nombre: str) -> str:
    ruta = _FUENTES_SISTEMA[nombre]
    if not Path(ruta).exists():  # pragma: no cover - depende del sistema
        raise FileNotFoundError(f"falta la fuente {ruta}: instala fonts-urw-base35 y fonts-dejavu-core")
    return ruta


@dataclass
class Palabra:
    """Texto escrito en la hoja: cadena, caja en puntos PDF (x0, y0, x1, y1), ángulo y etiqueta semántica."""

    texto: str
    caja: tuple[float, float, float, float]
    angulo: float
    etiqueta: str | None = None


@dataclass
class Hoja:
    doc: pymupdf.Document
    ancho: float = 841.0  # A1 apaisado
    alto: float = 594.0
    palabras: list[Palabra] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.page = self.doc.new_page(width=self.ancho * MM, height=self.alto * MM)
        self._fuentes: dict[str, pymupdf.Font] = {}
        for nombre in _FUENTES_SISTEMA:
            self._fuentes[nombre] = pymupdf.Font(fontfile=fuente_ttf(nombre))
            self.page.insert_font(fontname=nombre, fontfile=fuente_ttf(nombre))
        self.sh = self.page.new_shape()

    # ------------------------------------------------------------------ trazo
    def _fin(self, grosor: float, color, patron, relleno=None, cerrar: bool = False) -> None:
        dashes = None
        if patron:
            dashes = "[" + " ".join(f"{v * MM:.2f}" for v in patron) + "] 0"
        self.sh.finish(width=grosor * MM, color=color, fill=relleno, dashes=dashes, closePath=cerrar,
                       lineCap=0 if not patron else 1, lineJoin=1)

    @staticmethod
    def p(x: float, y: float) -> pymupdf.Point:
        return pymupdf.Point(x * MM, y * MM)

    def linea(self, x0, y0, x1, y1, grosor=FINA, color=NEGRO, patron=CONTINUA) -> None:
        self.sh.draw_line(self.p(x0, y0), self.p(x1, y1))
        self._fin(grosor, color, patron)

    def polilinea(self, pts, grosor=FINA, color=NEGRO, patron=CONTINUA, cerrar=False, relleno=None) -> None:
        if len(pts) < 2:
            return
        self.sh.draw_polyline([self.p(x, y) for x, y in pts])
        self._fin(grosor, color, patron, relleno, cerrar)

    def rect(self, x0, y0, x1, y1, grosor=FINA, color=NEGRO, patron=CONTINUA, relleno=None) -> None:
        self.polilinea([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], grosor, color, patron, True, relleno)

    def circulo(self, cx, cy, r, grosor=FINA, color=NEGRO, patron=CONTINUA, relleno=None) -> None:
        self.sh.draw_circle(self.p(cx, cy), r * MM)
        self._fin(grosor, color, patron, relleno)

    def arco(self, cx, cy, r, a0, a1, grosor=FINA, color=NEGRO, patron=CONTINUA, n: int | None = None) -> None:
        """Arco de a0 a a1 (grados antihorarios en la hoja)."""
        if n is None:
            n = max(6, int(abs(a1 - a0) / 4))
        pts = [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
                cy - r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]
        self.polilinea(pts, grosor, color, patron)

    def flecha(self, x, y, ang, largo=2.5, ancho=0.9, color=NEGRO) -> None:
        """Punta de flecha rellena con el vértice en (x, y) apuntando en la dirección ``ang``."""
        a = math.radians(ang)
        ux, uy = math.cos(a), -math.sin(a)
        bx, by = x - ux * largo, y - uy * largo
        nx, ny = -uy, ux
        self.polilinea([(x, y), (bx + nx * ancho / 2, by + ny * ancho / 2), (bx - nx * ancho / 2, by - ny * ancho / 2)],
                       grosor=MUY_FINA, color=color, cerrar=True, relleno=color)

    # ------------------------------------------------------------------ texto
    def tam_pt(self, alto_mm: float, fuente: str = "nar") -> float:
        return alto_mm * MM / _CAP[fuente]

    def ancho_texto(self, s: str, alto: float, fuente: str = "nar") -> float:
        """Ancho en mm del texto ``s`` con altura de mayúscula ``alto`` (mm)."""
        return self._fuentes[fuente].text_length(s, fontsize=self.tam_pt(alto, fuente)) / MM

    def texto(self, x, y, s: str, alto=2.5, ang=0.0, ancla="ib", fuente="nar", color=NEGRO,
              etiqueta: str | None = None) -> tuple[float, float, float, float]:
        """Escribe ``s``. ``ancla``: horizontal i|c|d (izquierda, centro, derecha) + vertical b|m|a
        (línea base, medio de la mayúscula, arriba). Devuelve la caja en mm (sin rotar si ang=0)."""
        if not s:
            return (x, y, x, y)
        if any(ord(c) > 0x24FF for c in s) or "℄" in s:
            fuente = "dej"
        w = self.ancho_texto(s, alto, fuente)
        dx = {"i": 0.0, "c": -w / 2, "d": -w}[ancla[0]]
        dy = {"b": 0.0, "m": alto / 2, "a": alto}[ancla[1]]  # en ejes locales, y local hacia arriba
        a = math.radians(ang)
        ca, sa = math.cos(a), math.sin(a)
        # origen de la línea base en la hoja (y hacia abajo)
        bx = x + dx * ca + dy * sa
        by = y - dx * sa + dy * ca
        pt = self.p(bx, by)
        fs = self.tam_pt(alto, fuente)
        morph = None if abs(ang) < 1e-9 else (pt, pymupdf.Matrix(ang))
        self.sh.insert_text(pt, s, fontsize=fs, fontname=fuente, color=color, morph=morph)
        # caja girada (descendente ~0,25 de la mayúscula)
        loc = [(0, -0.28 * alto), (w, -0.28 * alto), (w, alto * 1.05), (0, alto * 1.05)]
        pts = [(bx + u * ca - v * sa, by - u * sa - v * ca) for u, v in loc]
        xs = [q[0] for q in pts]
        ys = [q[1] for q in pts]
        caja = (min(xs) * MM, min(ys) * MM, max(xs) * MM, max(ys) * MM)
        self.palabras.append(Palabra(s, caja, ang, etiqueta))
        return (min(xs), min(ys), max(xs), max(ys))

    def parrafo(self, x, y, lineas: list[str], alto=2.2, interlinea=1.55, **kw) -> float:
        """Varias líneas hacia abajo. Devuelve la y de la última línea base."""
        for i, s in enumerate(lineas):
            self.texto(x, y + i * alto * interlinea, s, alto=alto, **kw)
        return y + (len(lineas) - 1) * alto * interlinea

    def cerrar(self) -> None:
        self.sh.commit()

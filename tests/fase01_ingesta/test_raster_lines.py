"""Rejilla sacada de la imagen (raster_lines.py): hojas escaneadas o montadas con imágenes, sin trazos vectoriales."""

from __future__ import annotations

import numpy as np
import pymupdf

from vellum.fase01_ingesta import tablas as T
from vellum.fase01_ingesta.preprocesado import lineas_raster as RL
from vellum.fase01_ingesta.tablas.segmentos import _merge
from vellum.fase01_ingesta.tablas import Seg


def image_page(img: np.ndarray, at=(50, 50)):
    """Página con la imagen en gris colocada a 72 ppp (1 px = 1 pt) en `at`."""
    h, w = img.shape
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=400)
    pix = pymupdf.Pixmap(pymupdf.csGRAY, w, h, img.astype(np.uint8).tobytes(), False)
    page.insert_image(pymupdf.Rect(at[0], at[1], at[0] + w, at[1] + h), pixmap=pix)
    return doc, page


def test_lineas_de_la_imagen_si_y_palabras_en_mayusculas_no():
    img = np.full((200, 400), 251, dtype=np.uint8)          # fondo amarillo claro en gris
    for y in (10, 40, 70, 100, 130):
        img[y, 20:380] = 199                                 # rayas de fila grises de 1 px
    for x in (20, 380):
        img[10:131, x:x + 2] = 20                            # bordes negros de 2 px
    # «Palabra» en mayúsculas: letras de 6 px con 1 px de hueco y un palo a media altura que las une al
    # cerrar huecos (E, S...). Larga como una línea, pero con tinta encima y debajo.
    for k in range(12):
        x0 = 40 + k * 7
        img[50:60, x0:x0 + 6] = 30
        img[51:59, x0 + 1:x0 + 5] = 251
        img[55, x0:x0 + 6] = 30
    doc, page = image_page(img)
    H, V = RL.raster_segments(page)
    Hm, Vm = _merge(H), _merge(V)
    ys = sorted(h.pos - 50 for h in Hm)                       # a 150 ppp, ±1 pt por el remuestreo
    assert len(ys) == 5 and all(abs(y - e) <= 1 for y, e in zip(ys, (10, 40, 70, 100, 130)))
    assert all(abs(h.a - 70) < 2 and abs(h.b - 430) < 2 for h in Hm)
    xs = sorted(v.pos - 50 for v in Vm)
    assert len(xs) == 2 and abs(xs[0] - 21) <= 1 and abs(xs[1] - 381) <= 1
    doc.close()


def test_sin_imagenes_no_hay_nada_que_buscar():
    doc = pymupdf.open()
    page = doc.new_page()
    page.draw_line((50, 50), (300, 50))
    assert RL.raster_segments(page) == ([], [])
    doc.close()


def w(x0, x1, y):
    return {"text": "x", "bbox": (x0, y - 3, x1, y + 3)}


ROWS = [100, 110, 120, 130, 140, 150, 160]                 # 6 filas entre 100 y 160


def band(a=0, b=300):
    return [Seg(y, a, b) for y in ROWS]


def datasheet_words(note_row=None):
    out = []
    for i, (ya, yb) in enumerate(zip(ROWS, ROWS[1:])):
        cy = (ya + yb) / 2
        if i == note_row:
            out.append(w(10, 290, cy))                       # nota que cruza toda la fila
            continue
        out += [w(10, 60 + 3 * i, cy), w(120, 140, cy), w(200, 250, cy)]
    return out


def test_columnas_virtuales_en_una_hoja_solo_con_rayas_de_fila():
    G = RL.virtual_columns(band(), [Seg(0, 100, 160), Seg(300, 100, 160)], datasheet_words())
    xs = sorted({round(g.pos) for g in G})
    assert len(xs) == 2 and 80 < xs[0] < 120 and 140 < xs[1] < 200
    assert all(g.a == 100 and g.b == 160 for g in G)


def test_una_nota_que_cruza_la_fila_no_se_corta():
    G = RL.virtual_columns(band(), [], datasheet_words(note_row=3))
    for g in G:            # ninguna guía pasa por la fila 3 (130-140)
        assert g.b <= 130 or g.a >= 140


def test_una_columna_dibujada_a_trozos_se_completa_sobre_ella():
    # La línea entre etiqueta y unidad (x=100) solo está en las tres primeras filas.
    V = [Seg(100.0, 100, 130)]
    G = RL.virtual_columns(band(), V, datasheet_words())
    at100 = [g for g in G if abs(g.pos - 100.0) < 0.01]
    assert at100 and all(g.a >= 130 for g in at100)          # solo en las filas que no la tienen


def test_tabla_ya_rayada_no_gana_columnas():
    V = [Seg(x, 100, 160) for x in (0, 100, 170, 300)]
    assert RL.virtual_columns(band(), V, datasheet_words()) == []


def test_el_blanco_a_la_derecha_de_una_columna_ancha_no_es_columna():
    # Service: texto alineado a la izquierda y mucho blanco a la derecha, entre dos verticales dibujadas.
    words = [w(110, 150 + 5 * i, (ya + yb) / 2) for i, (ya, yb) in enumerate(zip(ROWS, ROWS[1:]))]
    V = [Seg(x, 100, 160) for x in (0, 100, 300)]
    assert RL.virtual_columns(band(), V, words) == []


def test_las_guias_se_pintan_en_la_imagen_que_ve_el_modelo():
    img = np.full((100, 200), 255, dtype=np.uint8)
    clip = pymupdf.Rect(10, 20, 110, 70)                     # 2 px por punto
    out = RL.draw_guides(img, [Seg(60, 30, 50)], clip, 2.0)
    assert out[20:60, 99:101].max() == 0 and out[:20, 100].min() == 255 and img.min() == 255


def test_las_lineas_salen_como_trazos_de_get_drawings():
    H, V = [Seg(10, 0, 100)], [Seg(50, 0, 40)]
    h2, v2 = T.extract_segments(RL.as_drawings(H, V))
    assert [(s.pos, s.a, s.b) for s in h2] == [(10, 0, 100)]
    assert [(s.pos, s.a, s.b) for s in v2] == [(50, 0, 40)]

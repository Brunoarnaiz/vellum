"""Hoja A1 de GA de columna tumbada, con la composición de las EPC: alzado arriba, secciones de orientación en el
centro, tablas abajo y cajetín abajo a la derecha."""
from __future__ import annotations

import pymupdf

from ..lienzo import simbolos as S
from ..lienzo.hoja import Hoja
from ..lienzo.marco import Cajetin, cajetin, marco
from ..modelo import Equipo
from ..vistas import detalles
from ..vistas import tablas_epc as T
from ..vistas.alzado import alzado
from ..vistas.planta import anillo_base, seccion


def _bandas(e: Equipo) -> list[tuple[float | None, float | None, str | None]]:
    """Tramos de las secciones de orientación: una por tramo de virola de distinto diámetro, más el fondo."""
    cortes: list[float] = []
    for z0, z1, t in e.z_tramos():
        if t.tipo == "cone":
            continue
        cortes.append(z0)
    cortes = sorted(set(cortes) | {0.0})
    # agrupa tramos para no pasar de 4 secciones
    zs = [z for z in cortes if z > 0]
    zs = sorted(zs, reverse=True)
    while len(zs) > 3:
        zs.pop(len(zs) // 2)
    bandas: list[tuple[float | None, float | None, str | None]] = []
    arriba: float | None = None
    for z in zs:
        bandas.append((arriba, z, "top" if arriba is None else None))
        arriba = z
    bandas.append((arriba, None, "bottom"))
    return bandas


def _cota(z: float | None, arriba: bool) -> tuple[str, str]:
    if z is None:
        return ("TOP", "ARRIBA") if arriba else ("BOTTOM", "EL FONDO")
    return (f"+{z:.0f} TO T.L.", f"+{z:.0f} A LA T.L.")


def dibujar(e: Equipo, doc: pymupdf.Document | None = None) -> tuple[pymupdf.Document, Hoja]:
    doc = doc or pymupdf.open()
    h = Hoja(doc)
    marco(h)
    nubes = set(e.nubes)
    S.rosa(h, 32, 34, r=8)
    # alzado: la base del faldón a la derecha, el fondo superior a la izquierda
    escala = 50.0
    largo = (e.faldon.altura if e.faldon else 0) + e.tl_tl + max(
        (b.proyeccion for b in e.boquillas if b.ubicacion == "top_head"), default=e.prof_fondo(True))
    ox = 700 - (e.faldon.altura if e.faldon else 0) / escala
    alzado(h, e, ox, 140, escala, giro=90, nubes=nubes)
    # secciones de orientación
    bandas = _bandas(e)
    xs = [92, 252, 412, 572]
    y_sec = 268
    for (z_arr, z_ab, fondo), cx in zip(bandas, xs):
        a_en, a_es = _cota(z_arr, True)
        b_en, b_es = _cota(z_ab, False)
        if z_arr is None:
            en, es = f"SECTION FROM TOP TO {b_en}", f"SECCIÓN DESDE ARRIBA HASTA {b_es}"
        elif z_ab is None:
            en, es = f"SECTION FROM {a_en.replace(' TO T.L.', '')} TO BOTTOM", \
                f"SECCIÓN DESDE {a_es.replace(' A LA T.L.', '')} HASTA EL FONDO"
        else:
            en = f"SECTION FROM {a_en.replace(' TO T.L.', '')} TO {b_en}"
            es = f"SECCIÓN DESDE {a_es.replace(' A LA T.L.', '')} HASTA {b_es}"
        seccion(h, e, cx, y_sec, escala, z_arr, z_ab, fondo=fondo, nubes=nubes, titulo=(en, es), y_titulo=y_sec + 58)
    if e.faldon:
        anillo_base(h, e, 735, y_sec, escala, nubes=nubes, y_titulo=y_sec + 58)
    # tablas
    y_t = 345
    T.datos_diseno(h, e, 15, y_t, 178, nubes=nubes)
    x2 = 197
    _, y = T.cargas_base(h, e, x2, y_t, 222)
    _, y = T.pesos(h, e, x2, y + 3, 222, nubes=nubes)
    T.materiales(h, e, x2, y + 3, 222)
    x3 = 423
    _, y = T.cargas_boquillas(h, e, x3, y_t, 228)
    _, y_boq = T.boquillas(h, e, x3, y + 2, 228, nubes=nubes)
    x4 = 655
    _, y = T.notas(h, e, x4, y_t, 171)
    T.documentos(h, e, x4, y + 3, 171)
    # detalles en la franja libre entre las tablas de la izquierda y el cajetín
    y_det = max(y_t + 152, 500.0)
    detalles.banda(h, e, 15, y_det, 420, 579)
    cajetin(h, Cajetin(e.denominacion, e.tag, "GENERAL ARRANGEMENT", e.numero_plano, e.rev, f"1:{escala:.0f}",
                       proyecto=e.proyecto, cliente=e.cliente, unidad=e.unidad, revisiones=e.revisiones),
            826, 579, ancho=171)
    h.cerrar()
    return doc, h

"""Detalles a escala de un GA: boquilla en sección, salida de fondo por el faldón, silla de pernos y boca de hombre.

Cada detalle sale del modelo (bridas B16.5, tubo B36.10, placa de refuerzo, espesores) y lleva cotas y símbolos de
soldadura como en los planos de detalle de una EPC. Las cotas de los detalles repiten datos de la tabla y del alzado
con otra forma («Ø273,0», «16 THK.»), que es justo lo que confunde a un extractor que asocia por proximidad.
"""
from __future__ import annotations

import math

from ..lienzo import cotas
from ..lienzo import simbolos as S
from ..lienzo.hoja import AZUL, EJE, FINA, GRUESA, MEDIA, MUY_FINA, NEGRO, Hoja
from ..lienzo.vista import Vista
from ..modelo import Equipo, fraccion_nps
from ..vistas.alzado import _cota_tl


def _titulo(h: Hoja, x: float, y: float, nombre: str, escala: str) -> None:
    h.texto(x, y, f'DETAIL "{nombre}"', alto=2.8, ancla="cb", color=AZUL, etiqueta=f"detalle.{nombre}")
    w = h.ancho_texto(f'DETAIL "{nombre}"', 2.8)
    h.linea(x - w / 2, y + 0.8, x + w / 2, y + 0.8, grosor=FINA, color=AZUL)
    h.texto(x, y + 4.4, f"SCALE {escala}", alto=2.2, ancla="cb", color=AZUL)


def boquilla(h: Hoja, e: Equipo, marca: str, cx: float, cy: float, escala: float = 10.0) -> None:
    """Sección por el eje de una boquilla WN con placa de refuerzo: virola, cuello, placa, brida con resalte."""
    b = e.boquilla(marca)
    fl = b.brida()
    v = Vista(h, cx, cy, escala)
    t = e.esp_en(b.z)
    ro = e.ro_en(b.z)
    od, wt = b.od_tubo, max(6.0, b.od_tubo * 0.03)
    L = b.proyeccion - ro  # de la cara exterior de la virola a la cara de brida
    # virola (franja rayada) con su eje horizontal en y=0 del detalle
    v.rect(-od * 1.6, -t, od * 1.6, 0, grosor=GRUESA)
    v.rayado([(-od * 1.6, -t), (-od / 2, -t), (-od / 2, 0), (-od * 1.6, 0)], paso=1.2)
    v.rayado([(od / 2, -t), (od * 1.6, -t), (od * 1.6, 0), (od / 2, 0)], paso=1.2)
    if b.refuerzo:
        dp, tp = b.refuerzo
        v.rect(-dp / 2, 0, -od / 2, tp, grosor=MEDIA)
        v.rect(od / 2, 0, dp / 2, tp, grosor=MEDIA)
        v.rayado([(-dp / 2, 0), (-od / 2, 0), (-od / 2, tp), (-dp / 2, tp)], paso=1.0, ang=-45)
        v.rayado([(od / 2, 0), (dp / 2, 0), (dp / 2, tp), (od / 2, tp)], paso=1.0, ang=-45)
    # cuello (pared rayada) y brida WN con cubo y resalte
    y_brida = L - fl.thickness
    y_cubo = y_brida - fl.hub_length
    for s in (-1, 1):
        v.polilinea([(s * od / 2, -t - b.proy_interior), (s * od / 2, y_cubo), (s * fl.hub_diameter / 2 * 1.2, y_brida),
                     (s * fl.od / 2, y_brida), (s * fl.od / 2, L - fl.raised_face_height),
                     (s * fl.raised_face_diameter / 2, L - fl.raised_face_height), (s * fl.raised_face_diameter / 2, L),
                     (s * (od / 2 - wt), L), (s * (od / 2 - wt), -t - b.proy_interior)], grosor=MEDIA)
        v.rayado([(s * (od / 2 - wt), -t), (s * od / 2, -t), (s * od / 2, y_cubo), (s * fl.hub_diameter / 2 * 1.2, y_brida),
                  (s * fl.od / 2, y_brida), (s * fl.od / 2, L - fl.raised_face_height),
                  (s * fl.raised_face_diameter / 2, L - fl.raised_face_height), (s * fl.raised_face_diameter / 2, L),
                  (s * (od / 2 - wt), L)], paso=1.1)
        xb = s * fl.bolt_circle / 2
        v.linea(xb, y_brida - 5, xb, L + 5, grosor=MUY_FINA, patron=EJE)
    v.linea(0, -t - 60, 0, L + 80, grosor=MUY_FINA, patron=EJE)
    # cotas
    p = lambda x, y: v.h_xy(x, y)
    cotas.cota(h, p(fl.od / 2, L), p(fl.od / 2, 0), -8, f"{L:.0f}", alto=2.0)
    cotas.cota(h, p(-fl.od / 2, L), p(fl.od / 2, L), 6, f"Ø{fl.od:.1f}", alto=2.0)
    cotas.cota(h, p(-od / 2, y_cubo - 40), p(od / 2, y_cubo - 40), 0, f"Ø{od:.1f}", alto=1.9, extension=False)
    cotas.cota(h, p(-fl.bolt_circle / 2, L + 30), p(fl.bolt_circle / 2, L + 30), 11, f"B.C. Ø{fl.bolt_circle:.1f}",
               alto=1.8)
    if b.refuerzo:
        cotas.cota(h, p(-b.refuerzo[0] / 2, -t), p(b.refuerzo[0] / 2, -t), -4.5,
                   f"PAD Ø{b.refuerzo[0]:.0f} x {b.refuerzo[1]:.0f} THK.", alto=1.9)
    S.soldadura(h, *p(od / 2, 0), 40, f"{min(t, 12):.0f}", todo_alrededor=True)
    if b.refuerzo:
        S.soldadura(h, *p(b.refuerzo[0] / 2, b.refuerzo[1]), 30, f"{b.refuerzo[1] * 0.7:.0f}", todo_alrededor=True)
    S.soldadura(h, *p(-od / 2, y_cubo), 140, "BW")
    x0, y0 = p(-fl.od / 2, -t)
    h.texto(x0 - 2, y0 + 3, f"{t:.0f} THK.", alto=1.8, ancla="dm")
    h.texto(cx, y0 + 9.5, f'{fraccion_nps(b.nps)} #{b.clase} {b.tipo}{b.cara} {"SCH " + b.sch if b.sch not in ("STD",) else b.sch}',
            alto=1.9, ancla="cb")
    S.globo_hex(h, *p(-fl.od / 2 - 120, L - fl.thickness / 2), marca, alto=2.2)
    _titulo(h, cx, y0 + 15, marca, f"1:{escala:.0f}")


def salida_fondo(h: Hoja, e: Equipo, marca: str, cx: float, cy: float, escala: float = 25.0) -> None:
    """Salida de fondo con codo interior que atraviesa el faldón por un manguito."""
    b = e.boquilla(marca)
    fl = b.brida()
    fa = e.faldon
    v = Vista(h, cx, cy, escala)
    p = e.perfil_fondo(False, True)
    pts = [(r, -z) for r, z in p.points]
    v.polilinea(pts, grosor=GRUESA)
    v.polilinea([(-r, z) for r, z in pts], grosor=GRUESA)
    ro_f = fa.od / 2
    zfin = b.z - 700
    for s in (-1, 1):
        v.linea(s * ro_f, -e.prof_fondo(False) * 0.2, s * ro_f, zfin, grosor=GRUESA)
        v.linea(s * (ro_f - fa.espesor), -e.prof_fondo(False) * 0.25, s * (ro_f - fa.espesor), zfin, grosor=FINA)
    S.rotura(h, *v.h_xy(-ro_f - 150, zfin), *v.h_xy(ro_f + 150, zfin))
    od = b.od_tubo
    rc = 1.5 * od
    z_ap = -e.prof_fondo(False)
    for s in (-1, 1):
        v.linea(s * od / 2, z_ap, s * od / 2, b.z + rc, grosor=MEDIA)
    for rr in (rc - od / 2, rc + od / 2):
        v.polilinea([(rc - rr * math.cos(math.pi / 2 * k / 12), b.z + rc - rr * math.sin(math.pi / 2 * k / 12))
                     for k in range(13)], grosor=MEDIA)
    x_cara = b.proyeccion
    for s in (-1, 1):
        v.linea(rc, b.z + s * od / 2, x_cara - fl.thickness - fl.hub_length, b.z + s * od / 2, grosor=MEDIA)
    v.rect(x_cara - fl.thickness, b.z - fl.od / 2, x_cara, b.z + fl.od / 2, grosor=MEDIA)
    v.rect(ro_f - fa.espesor - 20, b.z - od / 2 - 40, ro_f + 60, b.z + od / 2 + 40, grosor=FINA)  # manguito
    v.linea(-ro_f - 300, 0, ro_f + 300, 0, grosor=MUY_FINA)
    h.texto(*v.h_xy(-ro_f - 250, 60), "B.T.L.", alto=1.8, ancla="ib")
    v.linea(0, 400, 0, zfin - 200, grosor=MUY_FINA, patron=EJE)
    q = lambda x, y: v.h_xy(x, y)
    cotas.cota(h, q(x_cara, 0), q(x_cara, b.z), 8, _cota_tl(b.z), alto=1.9)
    cotas.cota(h, q(0, b.z - fl.od / 2), q(x_cara, b.z - fl.od / 2), -7, f"{b.proyeccion:.0f} TO ℄", alto=1.9)
    S.globo_hex(h, *q(x_cara + 260, b.z), marca, alto=2.2)
    cotas.llamada(h, [q(ro_f + 30, b.z + od / 2 + 40), q(ro_f + 350, b.z + od / 2 + 600),
                      q(ro_f + 750, b.z + od / 2 + 600)], "SLEEVE (PO1)", alto=1.7, color=NEGRO)
    cotas.llamada(h, [q(rc * 0.7, b.z + rc * 0.3), q(-ro_f * 0.4, b.z - 450), q(-ro_f * 0.6, b.z - 450)],
                  f"{fraccion_nps(b.nps)} LR ELBOW 90°", alto=1.7, color=NEGRO)
    x0, y0 = q(0, zfin)
    _titulo(h, cx, y0 + 9, "A", f"1:{escala:.0f}")


def silla_pernos(h: Hoja, e: Equipo, cx: float, cy: float, escala: float = 10.0) -> None:
    """Silla de pernos del anillo base en alzado: faldón, anillo, cartelas, placa superior y perno."""
    fa = e.faldon
    v = Vista(h, cx, cy, escala)
    ro = fa.od / 2
    x_s = 0.0  # cara exterior del faldón en x=0, el anillo hacia la derecha
    salida = (fa.anillo_od - fa.od) / 2
    hc = 300.0
    v.rect(-fa.espesor, 0, x_s, hc + 250, grosor=GRUESA)
    v.rayado([(-fa.espesor, 0), (x_s, 0), (x_s, hc + 250), (-fa.espesor, hc + 250)], paso=1.0)
    v.rect(-(fa.od - fa.anillo_id) / 2, 0, salida, fa.anillo_espesor, grosor=GRUESA)
    v.rayado([(-(fa.od - fa.anillo_id) / 2, 0), (salida, 0), (salida, fa.anillo_espesor),
              (-(fa.od - fa.anillo_id) / 2, fa.anillo_espesor)], paso=1.0, ang=-45)
    v.rect(0, hc, salida, hc + 30, grosor=MEDIA)  # placa superior
    v.polilinea([(0, fa.anillo_espesor), (salida - 10, fa.anillo_espesor), (salida - 10, hc), (0, hc)], grosor=FINA)
    xb = (fa.bcd - fa.od) / 2
    v.linea(xb, -150, xb, hc + 140, grosor=MUY_FINA, patron=EJE)
    for s in (-1, 1):
        v.linea(xb + s * 21, -150, xb + s * 21, hc + 90, grosor=FINA)
    v.rect(xb - 38, hc + 30, xb + 38, hc + 70, grosor=FINA)  # tuerca
    q = lambda x, y: v.h_xy(x, y)
    cotas.cota(h, q(salida, 0), q(salida, hc + 30), -6, f"{hc + 30:.0f}", alto=1.9)
    cotas.cota(h, q(0, -60), q(xb, -60), 0, f"{xb:.0f}", alto=1.9, extension=False)
    cotas.cota(h, q(-fa.espesor, hc + 250), q(0, hc + 250), 5, f"{fa.espesor:.0f}", alto=1.8)
    cotas.llamada(h, [q(xb, hc + 100), q(xb + 120, hc + 260), q(xb + 260, hc + 260)],
                  f"{fa.perno} ANCHOR BOLT (BY OTHERS)", alto=1.7, color=NEGRO)
    cotas.llamada(h, [q(salida * 0.5, fa.anillo_espesor / 2), q(salida + 80, -120), q(salida + 220, -120)],
                  f"BASE RING {fa.anillo_espesor:.0f} THK.", alto=1.7, color=NEGRO)
    S.soldadura(h, *q(0, fa.anillo_espesor), 150, "10", todo_alrededor=False)
    x0, y0 = q(0, -150)
    _titulo(h, cx, y0 + 9, "B", f"1:{escala:.0f}")


def boca_hombre(h: Hoja, e: Equipo, marca: str, cx: float, cy: float, escala: float = 20.0) -> None:
    """Boca de hombre con tapa ciega y pescante, vista en alzado lateral."""
    b = e.boquilla(marca)
    fl = b.brida()
    v = Vista(h, cx, cy, escala)
    R = fl.od / 2
    L = b.proyeccion - e.ro_en(b.z)
    t = fl.thickness
    v.rect(-80, -R - 300, 0, R + 300, grosor=GRUESA)
    for s in (-1, 1):
        v.linea(0, s * b.od_tubo / 2, L - t - fl.hub_length, s * b.od_tubo / 2, grosor=MEDIA)
    v.rect(L - t, -R, L, R, grosor=MEDIA)
    v.rect(L, -R, L + t * 0.9, R, grosor=MEDIA)  # tapa ciega
    xp = L + t * 0.9 + 40
    v.linea(xp - 60, R + 80, xp - 60, R + 420, grosor=MEDIA)  # poste
    v.linea(xp - 60, R + 420, xp + 160, R + 420, grosor=MEDIA)  # brazo
    v.linea(xp + 160, R + 420, xp + 160, R * 0.3, grosor=FINA)
    v.circulo(xp + 160, R * 0.25, 25, grosor=FINA)
    v.rect(xp - 110, R + 60, xp - 10, R + 120, grosor=FINA)  # bisagra
    q = lambda x, y: v.h_xy(x, y)
    cotas.cota(h, q(0, -R - 60), q(L, -R - 60), -5, f"{L:.0f}", alto=1.9)
    cotas.cota(h, q(L + t + 40, -R), q(L + t + 40, R), -6, f"Ø{fl.od:.1f}", alto=1.9)
    cotas.llamada(h, [q(xp + 60, R + 420), q(xp + 300, R + 650), q(xp + 520, R + 650)], "DAVIT", alto=1.8,
                  color=NEGRO)
    cotas.llamada(h, [q(L + t * 0.45, -R * 0.4), q(L + 350, -R * 0.9), q(L + 560, -R * 0.9)], "BLIND FLANGE",
                  alto=1.8, color=NEGRO)
    S.globo_hex(h, *q(-300, 0), marca, alto=2.2)
    x0, y0 = q(0, -R - 300)
    _titulo(h, cx, y0 + 10, f"{marca} (TYP. M1-5)", f"1:{escala:.0f}")


def banda(h: Hoja, e: Equipo, x0: float, y0: float, x1: float, y1: float) -> None:
    """Coloca los detalles en la franja libre (x0, y0)-(x1, y1)."""
    h.linea(x0, y0 - 2, x1, y0 - 2, grosor=FINA)
    ancho = (x1 - x0) / 4
    yc = y0 + (y1 - y0) * 0.42
    principal = next((b.marca for b in e.boquillas if b.refuerzo and b.ubicacion == "shell"
                      and not b.marca.startswith("M") and b.nps <= 12), None)
    if principal:
        boquilla(h, e, principal, x0 + ancho * 0.5, yc + 18, escala=10.0)
    codo = next((b.marca for b in e.boquillas if b.direccion == "codo"), None)
    if codo and e.faldon:
        salida_fondo(h, e, codo, x0 + ancho * 1.35, y0 + 8, escala=55.0)
    if e.faldon:
        silla_pernos(h, e, x0 + ancho * 2.4, yc + 14, escala=10.0)
    m = next((b.marca for b in e.boquillas if b.pescante), None)
    if m:
        boca_hombre(h, e, m, x0 + ancho * 3.25, yc + 2, escala=25.0)

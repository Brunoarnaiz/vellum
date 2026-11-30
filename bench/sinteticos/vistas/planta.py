"""Secciones de orientación (plantas por tramos de altura) y planta del anillo base.

Convención de planta: 0° arriba y ángulos en sentido horario (``Equipo.convenciones``). Una dirección θ en la hoja
es ``(sin θ, −cos θ)`` porque la y de la hoja va hacia abajo. Cada boquilla lleva su marca en hexágono, su ángulo
(«45º») junto a la marca y la proyección escrita a lo largo del cuello («1500 TO ℄»), como en los GA de una EPC.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from ..lienzo import cotas
from ..lienzo import simbolos as S
from ..lienzo.hoja import AZUL, EJE, FANTASMA, FINA, GRUESA, MEDIA, MUY_FINA, NEGRO, OCULTA, Hoja
from ..modelo import Boquilla, Equipo


@dataclass
class Planta:
    cx: float
    cy: float
    escala: float
    caja: tuple[float, float, float, float]
    marcas: dict[str, tuple[float, float]]  # centro del hexágono de cada marca en la hoja


def _u(theta: float, conv_cero: float = 0.0, horario: bool = True) -> tuple[float, float]:
    a = math.radians((theta if horario else -theta) + conv_cero)
    return math.sin(a), -math.cos(a)


def _fmt_ang(a: float) -> str:
    a = a % 360
    return f"{a:.0f}º" if abs(a - round(a)) < 1e-6 else f"{a:.1f}º"


class _Planta:
    def __init__(self, h: Hoja, e: Equipo, cx: float, cy: float, escala: float, nubes: set[str]):
        self.h, self.e, self.cx, self.cy, self.k = h, e, cx, cy, 1.0 / escala
        self.escala = escala
        self.nubes = nubes
        self.ocupado: list[tuple[float, float, float, float]] = []
        self.marcas: dict[str, tuple[float, float]] = {}
        self.extremo = 0.0

    def p(self, theta: float, r: float) -> tuple[float, float]:
        ux, uy = _u(theta, self.e.convenciones.cero, self.e.convenciones.horario)
        return self.cx + ux * r * self.k, self.cy + uy * r * self.k

    def libre(self, caja) -> bool:
        x0, y0, x1, y1 = caja
        return all(x1 < a or x0 > c or y1 < b or y0 > d for a, b, c, d in self.ocupado)

    def envolvente(self, ro: float, ri: float, ro2: float | None = None) -> None:
        h, k = self.h, self.k
        h.circulo(self.cx, self.cy, ro * k, grosor=GRUESA)
        h.circulo(self.cx, self.cy, ri * k, grosor=FINA)
        if ro2:
            h.circulo(self.cx, self.cy, ro2 * k, grosor=FINA, patron=OCULTA)
        self.extremo = max(self.extremo, ro)

    def ejes(self, r: float) -> None:
        h = self.h
        L = r * self.k + 6
        h.linea(self.cx - L, self.cy, self.cx + L, self.cy, grosor=MUY_FINA, patron=EJE)
        h.linea(self.cx, self.cy - L, self.cx, self.cy + L, grosor=MUY_FINA, patron=EJE)

    def ocupar_texto(self, x, y, s: str, alto: float) -> None:
        w = self.h.ancho_texto(s, alto)
        self.ocupado.append((x - w / 2 - 0.5, y - alto, x + w / 2 + 0.5, y + alto))

    def cardinales(self, r_mm: float) -> float:
        """Rótulos 0º, 90º, 180º y 270º en los ejes; se alejan si caen sobre otra cosa. Devuelve el radio máximo."""
        r_max = r_mm
        for a in (0, 90, 180, 270):
            ux, uy = _u(a, self.e.convenciones.cero, self.e.convenciones.horario)
            s = _fmt_ang(a)
            w = self.h.ancho_texto(s, 2.6)
            r = r_mm
            for _ in range(30):
                px, py = self.cx + ux * r, self.cy + uy * r
                caja = (px - w / 2 - 0.6, py - 2.2, px + w / 2 + 0.6, py + 2.2)
                if self.libre(caja):
                    break
                r += 2.5
            self.ocupado.append(caja)
            self.h.texto(px, py, s, alto=2.6, ancla="cm", etiqueta=f"planta.{a}")
            r_max = max(r_max, r)
        return r_max

    # ------------------------------------------------------------ boquillas radiales
    def radial(self, b: Boquilla, ro: float) -> None:
        h, k = self.h, self.k
        fl = b.brida()
        th = b.orient
        ux, uy = _u(th, self.e.convenciones.cero, self.e.convenciones.horario)
        nx, ny = -uy, ux
        r_cara = b.proyeccion
        r_dorso = r_cara - fl.thickness
        r_cubo = r_dorso - fl.hub_length
        od = b.od_tubo
        for sgn in (-1, 1):
            a = self.p(th, ro)
            q = self.p(th, r_cubo)
            off = sgn * od / 2 * k
            h.linea(a[0] + nx * off, a[1] + ny * off, q[0] + nx * off, q[1] + ny * off, grosor=FINA)
            rh = max(od / 2 * 1.25, od / 2 + 6) * k * sgn
            d = self.p(th, r_dorso)
            h.linea(q[0] + nx * off, q[1] + ny * off, d[0] + nx * rh, d[1] + ny * rh, grosor=FINA)
        # brida: rectángulo de canto
        R = fl.od / 2 * k
        c0, c1 = self.p(th, r_dorso), self.p(th, r_cara)
        pts = [(c0[0] + nx * R, c0[1] + ny * R), (c1[0] + nx * R, c1[1] + ny * R), (c1[0] - nx * R, c1[1] - ny * R),
               (c0[0] - nx * R, c0[1] - ny * R)]
        h.polilinea(pts, grosor=MEDIA, cerrar=True)
        self.ocupado.append((min(q[0] for q in pts), min(q[1] for q in pts), max(q[0] for q in pts),
                             max(q[1] for q in pts)))
        if b.ciega:
            c2 = self.p(th, r_cara + fl.thickness * 0.9)
            h.polilinea([(c1[0] + nx * R, c1[1] + ny * R), (c2[0] + nx * R, c2[1] + ny * R),
                         (c2[0] - nx * R, c2[1] - ny * R), (c1[0] - nx * R, c1[1] - ny * R)], grosor=MEDIA)
        if b.pescante:
            # brazo del pescante y arco de giro de la tapa
            piv = self.p(th, r_cara - 80)
            piv = (piv[0] + nx * (R + 1.2), piv[1] + ny * (R + 1.2))
            h.circulo(*piv, 0.9, grosor=FINA)
            ang0 = math.degrees(math.atan2(-(c1[1] - piv[1]), c1[0] - piv[0]))
            h.arco(*piv, math.dist(piv, c1) + R * 0.3, ang0 - 70, ang0 + 5, grosor=MUY_FINA, patron=FANTASMA)
        if b.refuerzo:
            pr = b.refuerzo[0] / 2 * k
            a0 = self.p(th, ro)
            h.linea(a0[0] + nx * pr, a0[1] + ny * pr, a0[0] - nx * pr, a0[1] - ny * pr, grosor=FINA)
        self.extremo = max(self.extremo, r_cara + fl.thickness)
        # proyección escrita a lo largo del cuello
        ang_txt = math.degrees(math.atan2(-uy, ux))
        ta = cotas.legible(ang_txt)
        rm = (ro + r_dorso) / 2
        m = self.p(th, rm)
        lado = R + 0.8
        txt = f"{b.proyeccion:.0f} TO ℄"
        h.texto(m[0] + nx * lado, m[1] + ny * lado, txt, alto=1.9, ang=ta, ancla="cb" if True else "cm",
                color=AZUL, etiqueta=f"proy.{b.marca}")
        self._marca(b, r_cara + fl.thickness * (2 if b.ciega else 1), th,
                    texto_ang=_fmt_ang(b.orient_rotulo) if b.orient_rotulo is not None else None)

    def _marca(self, b: Boquilla, r_desde: float, th: float, *, texto_ang: str | None = None) -> None:
        """Hexágono de la marca más allá de la brida, con su ángulo al lado; se aleja si choca con otra."""
        h, k = self.h, self.k
        ux, uy = _u(th, self.e.convenciones.cero, self.e.convenciones.horario)
        alto = 2.3
        wm = h.ancho_texto(b.marca, alto) / 2 + 2.2
        sang = texto_ang if texto_ang is not None else _fmt_ang(th)
        wa = h.ancho_texto(sang, 2.2)
        r = r_desde * k + 4.5
        for _ in range(12):
            mx, my = self.cx + ux * r, self.cy + uy * r
            der = ux >= -0.2
            ax = mx + (wm + 1.2 if der else -(wm + 1.2 + wa))
            caja = (min(mx - wm, ax) - 0.5, my - 3.2, max(mx + wm, ax + wa) + 0.5, my + 3.2)
            if self.libre(caja):
                break
            r += 5.5
        self.ocupado.append(caja)
        fin = self.cx + ux * (r_desde * k + 0.6), self.cy + uy * (r_desde * k + 0.6)
        h.linea(*fin, mx - ux * 2.8, my - uy * 2.8, grosor=MUY_FINA, color=AZUL)
        S.globo_hex(h, mx, my, b.marca, alto=alto, etiqueta=f"planta.marca.{b.marca}")
        h.texto(ax, my, sang, alto=2.2, ancla="im", color=AZUL, etiqueta=f"planta.ang.{b.marca}")
        self.marcas[b.marca] = (mx, my)
        if b.marca in self.nubes:
            S.nube(h, caja[0] - 1.5, caja[1] - 1.5, caja[2] + 1.5, caja[3] + 1.5)
            S.triangulo_rev(h, caja[2] + 4, caja[1] - 1, self.e.rev)

    # ------------------------------------------------------------ boquillas de fondo
    def de_fondo(self, b: Boquilla) -> None:
        h, k = self.h, self.k
        fl = b.brida()
        if b.direccion == "codo":
            self.codo(b)
            return
        c = self.p(b.orient, b.radial)
        oculta = b.ubicacion == "bottom_head"
        pat = OCULTA if oculta else ()
        h.circulo(*c, fl.od / 2 * k, grosor=MEDIA, patron=pat)
        h.circulo(*c, b.od_tubo / 2 * k, grosor=FINA, patron=pat)
        if not oculta:
            for i in range(fl.bolt_count):
                a = 2 * math.pi * (i + 0.5) / fl.bolt_count
                h.circulo(c[0] + fl.bolt_circle / 2 * k * math.cos(a), c[1] + fl.bolt_circle / 2 * k * math.sin(a),
                          (fl.bolt_diameter + 3) / 2 * k, grosor=MUY_FINA)
        S.ejes_cruz(h, *c, fl.od / 2 * k + 1.5)
        if b.radial > 0:
            # cota radial desde el eje: «650»
            cotas.cota(h, (self.cx, self.cy), c, 0.0, f"{b.radial:.0f}", alto=1.9, extension=False,
                       etiqueta=f"radial.{b.marca}")
            self._marca(b, b.radial + fl.od / 2 + 120, b.orient)
        else:
            # boquilla en el eje: la marca va arriba a la derecha, sin ángulo
            self._marca(b, fl.od / 2 + 250, 45.0, texto_ang="℄")

    def codo(self, b: Boquilla) -> None:
        h, k = self.h, self.k
        fl = b.brida()
        th = b.orient
        ux, uy = _u(th, self.e.convenciones.cero, self.e.convenciones.horario)
        nx, ny = -uy, ux
        od = b.od_tubo
        r_cara = b.proyeccion
        r_dorso = r_cara - fl.thickness
        for sgn in (-1, 1):
            off = sgn * od / 2 * k
            a = self.p(th, 0)
            q = self.p(th, r_dorso - fl.hub_length)
            h.linea(a[0] + nx * off, a[1] + ny * off, q[0] + nx * off, q[1] + ny * off, grosor=FINA,
                    patron=OCULTA)
        h.circulo(self.cx, self.cy, od / 2 * k, grosor=FINA, patron=OCULTA)
        R = fl.od / 2 * k
        c0, c1 = self.p(th, r_dorso), self.p(th, r_cara)
        h.polilinea([(c0[0] + nx * R, c0[1] + ny * R), (c1[0] + nx * R, c1[1] + ny * R),
                     (c1[0] - nx * R, c1[1] - ny * R), (c0[0] - nx * R, c0[1] - ny * R)], grosor=MEDIA, cerrar=True)
        m = self.p(th, r_cara * 0.62)
        ta = cotas.legible(math.degrees(math.atan2(-uy, ux)))
        h.texto(m[0] + nx * (od / 2 * k + 1), m[1] + ny * (od / 2 * k + 1), f"{b.proyeccion:.0f} TO ℄", alto=1.9,
                ang=ta, ancla="cb", color=AZUL, etiqueta=f"proy.{b.marca}")
        self.extremo = max(self.extremo, r_cara + fl.thickness)
        self._marca(b, r_cara + fl.thickness, th)

    # ------------------------------------------------------------ accesorios y plataformas
    def munon(self, a, ro: float) -> None:
        h, k = self.h, self.k
        od, largo = a.datos["od"], a.datos["largo"]
        ux, uy = _u(a.orient, self.e.convenciones.cero, self.e.convenciones.horario)
        nx, ny = -uy, ux
        for sgn in (-1, 1):
            p0 = self.p(a.orient, ro)
            p1 = self.p(a.orient, ro + largo)
            off = sgn * od / 2 * k
            h.linea(p0[0] + nx * off, p0[1] + ny * off, p1[0] + nx * off, p1[1] + ny * off, grosor=MEDIA)
        p1, p2 = self.p(a.orient, ro + largo), self.p(a.orient, ro + largo + 25)
        R = od * 0.75 * k
        h.polilinea([(p1[0] + nx * R, p1[1] + ny * R), (p2[0] + nx * R, p2[1] + ny * R),
                     (p2[0] - nx * R, p2[1] - ny * R), (p1[0] - nx * R, p1[1] - ny * R)], grosor=MEDIA, cerrar=True)
        self.ocupado.append((min(p1[0], p2[0]) - R, min(p1[1], p2[1]) - R, max(p1[0], p2[0]) + R,
                             max(p1[1], p2[1]) + R))
        t = self.p(a.orient + 12, ro + largo * 0.5)
        h.texto(*t, "TRUNNION", alto=1.6, ancla="cm")
        self.ocupar_texto(*t, "TRUNNION", 1.6)
        self.extremo = max(self.extremo, ro + largo + 25)

    def plataforma(self, i: int, pl, ro: float) -> None:
        h, k = self.h, self.k
        r0 = ro + self.e.diseno.aislamiento_mm + 150
        r1 = r0 + pl.ancho
        barrido = ((pl.hasta - pl.desde) % 360) or 360
        n = max(8, int(barrido / 5))
        def arco(r):
            return [self.p(pl.desde + barrido * j / n, r) for j in range(n + 1)]
        h.polilinea(arco(r1), grosor=MUY_FINA, patron=FANTASMA)
        if barrido < 360:
            h.polilinea([self.p(pl.desde, r0), self.p(pl.desde, r1)], grosor=MUY_FINA, patron=FANTASMA)
            h.polilinea([self.p(pl.hasta, r0), self.p(pl.hasta, r1)], grosor=MUY_FINA, patron=FANTASMA)
        t = self.p(pl.desde + barrido / 2 if barrido < 360 else 200, r1 + 180)
        h.texto(*t, f"PLATFORM No.{i}", alto=1.7, ancla="cm")
        self.ocupar_texto(*t, f"PLATFORM No.{i}", 1.7)
        self.extremo_plataformas = max(getattr(self, "extremo_plataformas", 0.0), r1 + 400)


def _titulo(h: Hoja, x: float, y: float, en: str, es: str, escala: str) -> None:
    h.texto(x, y, en, alto=3.0, ancla="cb", color=AZUL, etiqueta="titulo_vista")
    w = h.ancho_texto(en, 3.0)
    h.linea(x - w / 2, y + 0.8, x + w / 2, y + 0.8, grosor=FINA, color=AZUL)
    h.texto(x, y + 4.6, es, alto=3.0, ancla="cb", color=AZUL)
    h.texto(x, y + 8.6, escala, alto=2.4, ancla="cb", color=AZUL)


def seccion(h: Hoja, e: Equipo, cx: float, cy: float, escala: float, z_arriba: float | None, z_abajo: float | None,
            *, fondo: str | None = None, nubes: set[str] | None = None, titulo: tuple[str, str] | None = None,
            y_titulo: float | None = None) -> Planta:
    """Sección vista desde arriba con las boquillas cuyo eje está entre ``z_abajo`` y ``z_arriba``.

    ``None`` en un extremo significa «hasta el fondo» (y entonces ``fondo`` dice qué fondo entra).
    """
    pl = _Planta(h, e, cx, cy, escala, nubes or set())
    zt = math.inf if z_arriba is None else z_arriba  # la sección de arriba recoge todo lo que quede por encima
    zb = -math.inf if z_abajo is None else z_abajo
    z_alto = min(zt, e.tl_tl) - 1
    z_bajo = max(zb, 0.0) + 1
    ro_max = max(e.ro_en(z_bajo), e.ro_en(z_alto))
    ro_min = min(e.ro_en(z_bajo), e.ro_en(z_alto))
    di = min(e.di_en(z_bajo), e.di_en(z_alto))
    pl.envolvente(ro_max, di / 2, ro_min if ro_max - ro_min > 1 else None)
    marcas = [b for b in e.boquillas if b.ubicacion == "shell" and zb <= b.z < zt]
    if fondo == "top":
        marcas += [b for b in e.boquillas if b.ubicacion == "top_head"]
    if fondo == "bottom":
        marcas += [b for b in e.boquillas if b.ubicacion == "bottom_head"]
    # primero lo que ocupa sitio fijo
    for a in e.accesorios:
        if a.tipo == "trunnion" and zb <= a.z < zt:
            pl.munon(a, e.ro_en(a.z))
    for i, p in enumerate(e.plataformas, 1):
        if zb <= p.z < zt:
            pl.plataforma(i, p, e.ro_en(p.z))
    for b in sorted(marcas, key=lambda b: (b.ubicacion != "shell", b.orient)):
        if b.ubicacion == "shell":
            pl.radial(b, e.ro_en(b.z))
        else:
            pl.de_fondo(b)
    r_card = pl.extremo * pl.k + 3.5
    pl.ejes(pl.extremo)
    r_card = pl.cardinales(r_card)
    R = max(r_card + 6, getattr(pl, "extremo_plataformas", 0.0) * pl.k,
            max((max(abs(c[0] - cx), abs(c[2] - cx), abs(c[1] - cy), abs(c[3] - cy)) for c in pl.ocupado), default=0))
    caja = (cx - R, cy - R, cx + R, cy + R)
    if titulo:
        _titulo(h, cx, y_titulo if y_titulo is not None else cy + R + 2, titulo[0], titulo[1], f"1:{escala:.0f}")
    return Planta(cx, cy, escala, caja, pl.marcas)


def anillo_base(h: Hoja, e: Equipo, cx: float, cy: float, escala: float, *, nubes: set[str] | None = None,
                y_titulo: float | None = None) -> Planta:
    """Planta del faldón y del anillo base: pernos, círculo de pernos, aberturas, salida de fondo y orejeta."""
    fa = e.faldon
    assert fa is not None
    pl = _Planta(h, e, cx, cy, escala, nubes or set())
    k = pl.k
    ro = (fa.od or e.di_inf + 2 * e.tramos[0].espesor) / 2
    h.circulo(cx, cy, fa.anillo_od / 2 * k, grosor=GRUESA)
    h.circulo(cx, cy, fa.anillo_id / 2 * k, grosor=FINA)
    h.circulo(cx, cy, ro * k, grosor=MEDIA)
    h.circulo(cx, cy, (ro - fa.espesor) * k, grosor=FINA)
    h.circulo(cx, cy, fa.bcd / 2 * k, grosor=MUY_FINA, patron=EJE)
    paso = 360.0 / fa.n_pernos
    for i in range(fa.n_pernos):
        a = fa.desfase_pernos + i * paso
        c = pl.p(a, fa.bcd / 2)
        h.circulo(*c, 30 * k, grosor=FINA)
        # cartelas a cada lado del perno
        ux, uy = _u(a)
        nx, ny = -uy, ux
        for sg in (-1, 1):
            p0 = pl.p(a, ro)
            p1 = pl.p(a, fa.anillo_od / 2)
            h.linea(p0[0] + nx * sg * 60 * k, p0[1] + ny * sg * 60 * k, p1[0] + nx * sg * 60 * k,
                    p1[1] + ny * sg * 60 * k, grosor=MUY_FINA)
    pl.extremo = fa.anillo_od / 2
    # cotas del patrón de pernos (como en los GA de una EPC: paso típico y desfase del primero)
    r_arc = fa.anillo_od / 2 * k + 3
    cotas.angular(h, cx, cy, r_arc + 5, 90 - fa.desfase_pernos - paso, 90 - fa.desfase_pernos,
                  f"{paso:.0f}° (TYP.)" if paso == round(paso) else f"{paso:.2f}° (TYP.)", etiqueta="faldon.paso")
    cotas.angular(h, cx, cy, r_arc, 90 - fa.desfase_pernos, 90, f"{fa.desfase_pernos:.1f}°", etiqueta="faldon.desfase")
    pl.ocupado.append((cx - 2, cy - r_arc - 12, cx + 22, cy - r_arc + 1))
    h.texto(cx + fa.anillo_od / 2 * k * 0.45, cy - fa.anillo_od / 2 * k - 15, f"B.C.D. = Ø {fa.bcd:.0f}", alto=2.4,
            ancla="ib", color=AZUL, etiqueta="faldon.bcd")
    h.texto(cx + fa.anillo_od / 2 * k * 0.45, cy - fa.anillo_od / 2 * k - 11, f"n = {fa.n_pernos} {fa.perno} ANCHOR BOLTS",
            alto=2.4, ancla="ib", color=AZUL, etiqueta="faldon.pernos")
    for txt, r, ang, et in ((f"SKIRT O.D. Ø {ro * 2:.0f}", ro, 205, "faldon.od"),
                            (f"BASE RING O.D. Ø {fa.anillo_od:.0f}", fa.anillo_od / 2, 228, "faldon.anillo_od"),
                            (f"BASE RING I.D. Ø {fa.anillo_id:.0f}", fa.anillo_id / 2, 250, "faldon.anillo_id")):
        p0 = pl.p(ang, r)
        ux, uy = _u(ang)
        p1 = (p0[0] - 10, p0[1] + 4)
        cotas.llamada(h, [p0, p1, (p1[0] - 4, p1[1])], txt, alto=1.9, color=AZUL, etiqueta=et)
    for ab in fa.aberturas:
        c = pl.p(ab.orient, ro)
        ux, uy = _u(ab.orient)
        nx, ny = -uy, ux
        w = ab.diametro / 2 * k
        t = 30 * k
        h.polilinea([(c[0] + nx * w - ux * t, c[1] + ny * w - uy * t), (c[0] + nx * w + ux * t, c[1] + ny * w + uy * t),
                     (c[0] - nx * w + ux * t, c[1] - ny * w + uy * t), (c[0] - nx * w - ux * t, c[1] - ny * w - uy * t)],
                    grosor=MEDIA, cerrar=True, relleno=(1, 1, 1))
        if ab.tipo == "access":
            q = pl.p(ab.orient, ro - 450)
            h.texto(*q, ab.marca, alto=2.0, ancla="cm", etiqueta=f"abertura.{ab.marca}")
            q2 = pl.p(ab.orient, ro - 750)
            h.texto(*q2, _fmt_ang(ab.orient), alto=2.0, ancla="cm", color=AZUL)
        elif ab.tipo == "pipe":
            q = pl.p(ab.orient + 9, ro - 300)
            h.texto(*q, ab.marca, alto=1.8, ancla="cm", etiqueta=f"abertura.{ab.marca}")
    for a in e.accesorios:
        if a.tipo == "tailing_lug":
            c = pl.p(a.orient, fa.anillo_od / 2)
            ux, uy = _u(a.orient)
            nx, ny = -uy, ux
            L, W = 380 * k, 130 * k
            h.polilinea([(c[0] + nx * W, c[1] + ny * W), (c[0] + nx * W + ux * L, c[1] + ny * W + uy * L),
                         (c[0] - nx * W + ux * L, c[1] - ny * W + uy * L), (c[0] - nx * W, c[1] - ny * W)], grosor=MEDIA)
            q = pl.p(a.orient, fa.anillo_od / 2 + 700)
            h.texto(*q, "TAILING LUG", alto=1.9, ancla="cm")
            pl.extremo = max(pl.extremo, fa.anillo_od / 2 + 380)
        if a.tipo == "grounding_lug":
            c = pl.p(a.orient, ro + 60)
            h.rect(c[0] - 1.2, c[1] - 1.2, c[0] + 1.2, c[1] + 1.2, grosor=FINA)
            q = pl.p(a.orient, ro - 520)
            h.texto(*q, "GROUNDING LUG", alto=1.5, ancla="cm",
                    ang=cotas.legible(math.degrees(math.atan2(-_u(a.orient)[1], _u(a.orient)[0])) + 90))
    for b in e.boquillas:
        if b.direccion == "codo":
            pl.codo(b)
    r_card = max(pl.extremo * k + 3.5, fa.anillo_od / 2 * k + 9)
    pl.ejes(pl.extremo)
    r_card = pl.cardinales(r_card)
    R = r_card + 8
    _titulo(h, cx, y_titulo if y_titulo is not None else cy + R + 2, "SECTION FROM B.T.L. TO BASE RING",
            "SECCIÓN DESDE LA T.L. INFERIOR AL ANILLO BASE", f"1:{escala:.0f}")
    return Planta(cx, cy, escala, (cx - R, cy - R, cx + R, cy + R), pl.marcas)


__all__ = ["seccion", "anillo_base", "Planta"]

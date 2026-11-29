"""Alzado de un equipo vertical (o columna tumbada con ``giro=90``), proyectado de verdad.

El observador mira desde la orientación ``desde`` (por defecto 180°, mirando al norte). Una boquilla a θ tiene
componente lateral ``sin(θ − frente)`` y de profundidad ``cos(θ − frente)``: si apunta hacia el fondo de la vista
queda detrás de la envolvente y se dibuja en trazo oculto; si apunta al observador se ve la cara de la brida con
sus taladros. Las cotas de boquilla van en filas como en un GA de EPC: «+23765 TO T.L.» y el hexágono de la marca.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from ..lienzo import cotas
from ..lienzo import simbolos as S
from ..lienzo.hoja import AZUL, EJE, FANTASMA, FINA, GRUESA, MEDIA, MUY_FINA, NEGRO, OCULTA, ROJO, Hoja
from ..lienzo.vista import Vista
from ..modelo import Boquilla, Equipo, fraccion_nps
from .etiquetas import Etiqueta, empaquetar
from .piezas import brida_axial, brida_perfil_x, elipse, munon, pescante, tubo_x, tubo_z


@dataclass
class Alzado:
    vista: Vista
    caja: tuple[float, float, float, float]
    caras: dict[str, tuple[float, float]] = field(default_factory=dict)  # marca -> cara de brida en la hoja


def eje(v: Vista) -> float:
    """Ángulo de hoja de un texto escrito a lo largo del eje del equipo."""
    return cotas.legible(v.ang(90))


def transversal(v: Vista) -> float:
    """Ángulo de hoja de un texto escrito en transversal (a lo largo de una línea de tangencia o bandeja)."""
    return cotas.legible(v.ang(0))


def _cota_tl(z: float) -> str:
    return f"{'+' if z >= 0 else '-'}{abs(z):.0f} TO T.L." if abs(z - round(z)) < 1e-6 else \
        f"{'+' if z >= 0 else '-'}{abs(z):.1f} TO T.L."


class _Dibujo:
    def __init__(self, h: Hoja, e: Equipo, v: Vista, desde: float, nubes: set[str]):
        self.h, self.e, self.v = h, e, v
        self.frente = (desde + 180.0) % 360.0
        self.nubes = nubes
        self.caras: dict[str, tuple[float, float]] = {}
        self.extremos: list[tuple[float, float]] = []  # (x, z) de modelo ocupados, para cotas y etiquetas

    def lat(self, orient: float) -> tuple[float, float]:
        a = math.radians(orient - self.frente)
        return math.sin(a), math.cos(a)

    # ------------------------------------------------------------------ envolvente
    def envolvente(self) -> None:
        e, v = self.e, self.v
        for z0, z1, t in e.z_tramos():
            r0 = t.di / 2 + t.espesor + t.chapado
            r1 = t.di_arriba / 2 + t.espesor + t.chapado
            for s in (-1, 1):
                v.linea(s * r0, z0, s * r1, z1, grosor=GRUESA)
            v.linea(-r0, z0, r0, z0, grosor=FINA)  # costura circunferencial
            if t.chapado:
                ri0, ri1 = t.di / 2, t.di_arriba / 2
                for s in (-1, 1):
                    v.linea(s * ri0, z0, s * ri1, z1, grosor=MUY_FINA, patron=OCULTA)
        top = e.tl_tl
        rt = e.di_sup / 2 + e.tramos[-1].espesor
        v.linea(-rt, top, rt, top, grosor=FINA)
        # fondos
        for arriba in (True, False):
            p = e.perfil_fondo(arriba, True)
            sgn = 1 if arriba else -1
            base = top if arriba else 0.0
            pts = [(r, base + sgn * zz) for r, zz in p.points]
            v.polilinea(pts, grosor=GRUESA)
            v.polilinea([(-r, zz) for r, zz in pts], grosor=GRUESA)
        # líneas de tangencia y eje
        alto_total = top + e.prof_fondo(True) + 1500
        bajo = -(e.faldon.altura if e.faldon else e.prof_fondo(False)) - 600
        v.linea(0, bajo, 0, alto_total, grosor=MUY_FINA, patron=EJE)
        rmax = max(e.ro_en(0), e.ro_en(top))
        for z in (0.0, top):
            r = e.ro_en(z)
            for s in (-1, 1):
                v.linea(s * (r + 80), z, s * (r + 700), z, grosor=MUY_FINA)
            self.h.texto(*v.h_xy(-(r + 420), z + 60), "T.L.", alto=2.2, ang=transversal(v), ancla="cb",
                         etiqueta="tl")
        self.extremos += [(rmax, top), (-rmax, 0)]

    def faldon(self) -> None:
        e, v = self.e, self.v
        fa = e.faldon
        if not fa:
            return
        ro = (fa.od or e.di_inf + 2 * e.tramos[0].espesor) / 2
        zb = -fa.altura
        z_union = -min(e.prof_fondo(False) * 0.25, 150.0)
        for s in (-1, 1):
            v.linea(s * ro, z_union, s * ro, zb + fa.anillo_espesor, grosor=GRUESA)
            v.linea(s * (ro - fa.espesor), z_union - 40, s * (ro - fa.espesor), zb + fa.anillo_espesor,
                    grosor=FINA, patron=OCULTA)
        v.rect(-fa.anillo_od / 2, zb, fa.anillo_od / 2, zb + fa.anillo_espesor, grosor=GRUESA)
        # cartelas de los pernos que se ven de canto
        for k in range(fa.n_pernos):
            a = fa.desfase_pernos + 360.0 * k / fa.n_pernos
            s, c = self.lat(a)
            x = fa.bcd / 2 * s
            if c <= 0:
                for dx in (-60, 60):
                    v.linea(x + dx, zb + fa.anillo_espesor, x + dx, zb + fa.anillo_espesor + 300, grosor=FINA)
                v.linea(x - 90, zb + fa.anillo_espesor + 300, x + 90, zb + fa.anillo_espesor + 300, grosor=FINA)
                v.linea(x, zb - 250, x, zb + fa.anillo_espesor + 380, grosor=MUY_FINA, patron=EJE)
        # ignifugado (trazo fantasma por fuera)
        if fa.ignifugado:
            for s in (-1, 1):
                v.linea(s * (ro + fa.ignifugado), z_union - 200, s * (ro + fa.ignifugado),
                        zb + fa.anillo_espesor + 50, grosor=MUY_FINA, patron=FANTASMA)
        # aberturas
        for ab in fa.aberturas:
            s, c = self.lat(ab.orient)
            x = ro * s
            z = zb + ab.z
            r = ab.diametro / 2
            oculta = c > 0.05
            if ab.tipo == "vent":
                elipse(self.v, x, z, r * abs(c) + 4, r, grosor=FINA, patron=OCULTA if oculta else ())
                continue
            elipse(self.v, x, z, max(r * abs(c), 6), r, grosor=MEDIA, patron=OCULTA if oculta else ())
            if ab.tipo == "access" and not oculta:
                elipse(self.v, x, z, max((r + 60) * abs(c), 8), r + 60, grosor=FINA)
        self.extremos.append((fa.anillo_od / 2, zb))
        self.extremos.append((-fa.anillo_od / 2, zb))

    def bandejas(self) -> None:
        e, v, h = self.e, self.v, self.h
        for bd in e.bandejas:
            ri = e.di_en(bd.z) / 2
            pat = (6.0, 1.5) if bd.tipo != "CHIMNEY" else ()
            v.linea(-ri, bd.z, ri, bd.z, grosor=FINA, patron=pat)
            v.linea(-ri, bd.z + 60, -ri + 70, bd.z + 60, grosor=MUY_FINA)  # anillo soporte
            v.linea(ri, bd.z + 60, ri - 70, bd.z + 60, grosor=MUY_FINA)
            texto = f"TRAY Nº {bd.numero}" if bd.tipo != "CHIMNEY" else "CHIMNEY TRAY"
            h.texto(*v.h_xy(-ri * 0.32, bd.z + 120), texto, alto=1.8, ang=transversal(v), ancla="cb",
                    etiqueta=f"bandeja.{bd.numero}")
            if bd.tipo == "CHIMNEY":
                for xc in (-ri * 0.5, 0, ri * 0.5):
                    v.rect(xc - 150, bd.z, xc + 150, bd.z + 650, grosor=FINA)
                    v.rect(xc - 220, bd.z + 650, xc + 220, bd.z + 720, grosor=FINA)

    # ------------------------------------------------------------------ boquillas
    def boquilla(self, b: Boquilla) -> None:
        if b.ubicacion == "shell":
            self._radial(b)
        elif b.direccion == "codo":
            self._codo(b)
        else:
            self._de_fondo(b)

    def _radial(self, b: Boquilla) -> None:
        e, v = self.e, self.v
        fl = b.brida()
        s, c = self.lat(b.orient)
        z = b.z
        ro = e.ro_en(z)
        x_sup = ro * s
        x_cara = b.proyeccion * s
        sentido = 1.0 if s >= 0 else -1.0
        detras = c > 0.15
        oculta_brida = detras and abs(x_cara) + fl.od / 2 * abs(c) < ro
        x_dorso = x_cara - sentido * (fl.thickness + fl.hub_length) * abs(s)
        if abs(s) > 0.02:
            # cuello: lo que queda dentro del contorno, oculto si va por detrás
            x_lim = sentido * ro
            if detras:
                tubo_x(v, x_sup, x_lim if abs(x_dorso) > ro else x_dorso, z, b.od_tubo, oculta=True)
                if abs(x_dorso) > ro:
                    tubo_x(v, x_lim, x_dorso, z, b.od_tubo)
            else:
                tubo_x(v, x_sup, x_dorso, z, b.od_tubo)
        if b.refuerzo and c < -0.4:
            elipse(v, x_sup, z, b.refuerzo[0] / 2 * abs(c), b.refuerzo[0] / 2, grosor=MUY_FINA)
        brida_perfil_x(v, x_cara, z, sentido, c, fl.od, fl.thickness, b.od_tubo, fl.hub_length, oculta=oculta_brida,
                       bcd=fl.bolt_circle, n_pernos=fl.bolt_count, d_perno=fl.bolt_diameter + 3, ciega=b.ciega)
        if b.pescante and abs(s) > 0.3 and not oculta_brida:
            pescante(v, x_cara + sentido * fl.thickness * 0.9 * abs(s), z, sentido, fl.od / 2)
        cara = (x_cara + sentido * (fl.thickness if b.ciega else 0) * abs(s), z)
        self.caras[b.marca] = self.v.h_xy(*cara)
        self.extremos.append((x_cara + sentido * fl.thickness * 2 * abs(s), z))

    def _de_fondo(self, b: Boquilla) -> None:
        e, v = self.e, self.v
        fl = b.brida()
        arriba = b.ubicacion == "top_head"
        s, c = self.lat(b.orient)
        x = b.radial * s
        p = e.perfil_fondo(arriba, True)
        zs = p.z_at(abs(b.radial))
        if arriba:
            z_sup = e.tl_tl + zs
            z_cara = e.tl_tl + b.proyeccion
            sz = 1.0
            oculta = False
        else:
            z_sup = -zs
            z_cara = -b.proyeccion
            sz = -1.0
            oculta = e.faldon is not None
        z_dorso = z_cara - sz * fl.thickness
        z_cubo = z_dorso - sz * fl.hub_length
        tubo_z(v, x, z_sup, z_cubo, b.od_tubo, oculta=oculta)
        brida_axial(v, x, z_cara, sz, fl.od, fl.thickness, b.od_tubo, fl.hub_length, oculta=oculta, ciega=b.ciega)
        self.caras[b.marca] = v.h_xy(x, z_cara + sz * (fl.thickness * 0.9 if b.ciega else 0))
        self.extremos.append((x, z_cara + sz * fl.thickness * 2))

    def _codo(self, b: Boquilla) -> None:
        """Salida de fondo con codo: baja por el eje y sale en horizontal a la orientación de la boquilla."""
        e, v = self.e, self.v
        fl = b.brida()
        s, c = self.lat(b.orient)
        z = b.z
        z_fondo = -e.prof_fondo(False)
        r_codo = 1.5 * b.od_tubo
        tubo_z(v, 0, z_fondo, z + r_codo, b.od_tubo, oculta=True)
        # codo de 90° (de canto se ve como cuarto de círculo en x si hay componente lateral)
        sentido = 1.0 if s >= 0 else -1.0
        n = 10
        for rr, pat in ((r_codo - b.od_tubo / 2, OCULTA), (r_codo + b.od_tubo / 2, OCULTA)):
            v.polilinea([(sentido * abs(s) * (r_codo - rr * math.cos(math.pi / 2 * k / n)),
                          z + r_codo - rr * math.sin(math.pi / 2 * k / n)) for k in range(n + 1)],
                        grosor=FINA, patron=pat)
        ro_f = (e.faldon.od or 0) / 2 if e.faldon else e.ro_en(0)
        x_cara = b.proyeccion * s
        x_dorso = x_cara - sentido * (fl.thickness + fl.hub_length) * abs(s)
        x_ini = sentido * r_codo * abs(s)
        x_lim = sentido * ro_f
        if abs(s) > 0.05:
            tubo_x(v, x_ini, x_lim, z, b.od_tubo, oculta=True)
            tubo_x(v, x_lim, x_dorso, z, b.od_tubo)
        brida_perfil_x(v, x_cara, z, sentido, c, fl.od, fl.thickness, b.od_tubo, fl.hub_length,
                       bcd=fl.bolt_circle, n_pernos=fl.bolt_count, d_perno=fl.bolt_diameter + 3)
        self.caras[b.marca] = v.h_xy(x_cara, z)
        self.extremos.append((x_cara + sentido * fl.thickness * 2, z))

    # ------------------------------------------------------------------ accesorios
    def accesorios(self) -> None:
        e, v, h = self.e, self.v, self.h
        for a in e.accesorios:
            s, c = self.lat(a.orient)
            if a.tipo == "trunnion":
                ro = e.ro_en(a.z)
                if abs(s) > 0.3:
                    munon(v, ro * s, a.z, 1.0 if s > 0 else -1.0, a.datos["od"], a.datos["largo"])
                    self.extremos.append(((ro + a.datos["largo"] + 25) * s, a.z))
            elif a.tipo == "tailing_lug" and e.faldon:
                zb = -e.faldon.altura
                x = e.faldon.anillo_od / 2 * s
                w = 260
                v.polilinea([(x - w / 2, zb), (x - w / 2, zb - 380), (x + w / 2, zb - 380), (x + w / 2, zb)],
                            grosor=MEDIA)
                v.circulo(x, zb - 230, 55, grosor=FINA)
                self.extremos.append((x, zb - 400))
            elif a.tipo == "insulation_ring":
                ro = e.ro_en(a.z)
                for sg in (-1, 1):
                    v.linea(sg * ro, a.z, sg * (ro + e.diseno.aislamiento_mm), a.z, grosor=FINA)
            elif a.tipo in ("grounding_lug", "nameplate"):
                ro = (e.faldon.od / 2) if (e.faldon and a.z < 0) else e.ro_en(a.z)
                if c <= 0.2:
                    x = ro * s
                    w, hh = (120, 50) if a.tipo == "grounding_lug" else (300, 200)
                    v.rect(x - w / 2 * abs(c) - 5, a.z - hh / 2, x + w / 2 * abs(c) + 5, a.z + hh / 2, grosor=FINA)

    def plataformas(self) -> None:
        e, v, h = self.e, self.v, self.h
        for i, p in enumerate(e.plataformas, 1):
            ro = e.ro_en(p.z) + e.diseno.aislamiento_mm + 150
            angs = [p.desde + (((p.hasta - p.desde) % 360) or 360) * k / 24 for k in range(25)]
            xs = [math.sin(math.radians(a - self.frente)) for a in angs]
            xmin, xmax = min(xs), max(xs)
            for sg, lim in ((1, xmax), (-1, xmin)):
                if sg * lim > 0.2:
                    x0 = sg * ro
                    x1 = sg * (ro + p.ancho) * abs(lim)
                    v.polilinea([(x0, p.z), (x1, p.z), (x1, p.z + 1100), (x0, p.z + 1100)], grosor=MUY_FINA,
                                patron=FANTASMA)
                    v.linea(x0, p.z + 550, x1, p.z + 550, grosor=MUY_FINA, patron=FANTASMA)
            sg = 1 if xmax >= -xmin else -1
            xt = sg * (ro + p.ancho * 0.5 * max(abs(xmax), abs(xmin)))
            for k, linea in enumerate((f"PLATFORM No.{i}", _cota_tl(p.z), "(BY OTHERS)")):
                h.texto(*v.h_xy(xt, p.z + 850 - 300 * k), linea, alto=1.6, ang=transversal(v), ancla="cm",
                        color=NEGRO, etiqueta=f"plataforma.{i}" if k == 1 else None)


def alzado(h: Hoja, e: Equipo, ox: float, oy: float, escala: float, *, giro: float = 90.0, desde: float = 180.0,
           nubes: set[str] | None = None) -> Alzado:
    v = Vista(h, ox, oy, escala, giro)
    d = _Dibujo(h, e, v, desde, nubes or set())
    d.envolvente()
    d.faldon()
    d.bandejas()
    for b in e.boquillas:
        d.boquilla(b)
    d.accesorios()
    d.plataformas()
    _cdg(h, e, v)
    _rotulos(h, e, v, d)
    xs = [v.h_xy(x, z) for x, z in d.extremos]
    caja = (min(p[0] for p in xs), min(p[1] for p in xs), max(p[0] for p in xs), max(p[1] for p in xs))
    filas_arriba, filas_abajo = _etiquetas_boquillas(h, e, v, d, caja)
    _llamadas_extremos(h, e, v, caja)
    _cotas_generales(h, e, v, caja, filas_arriba, filas_abajo)
    return Alzado(v, caja, d.caras)


def _hueco(e: Equipo, z0: float, z1: float, zm: float, evitar: float | None = None) -> float:
    """Centro del hueco entre bandejas (y extremos del tramo) más cercano a ``zm``, distinto de ``evitar``."""
    cortes = sorted({z0, z1, *[bd.z for bd in e.bandejas if z0 < bd.z < z1]})
    huecos = [((a + b) / 2, b - a) for a, b in zip(cortes, cortes[1:]) if b - a > 250]
    if evitar is not None:
        huecos = [hh for hh in huecos if abs(hh[0] - evitar) > 1] or huecos
    if not huecos:
        return zm
    return min(huecos, key=lambda hh: abs(hh[0] - zm))[0]


def _cdg(h: Hoja, e: Equipo, v: Vista) -> None:
    for oper, texto in ((False, "CDG (EMPTY)"), (True, "CDG (OPERATION)")):
        z = e.cdg(oper)
        x, y = v.h_xy(0, z)
        S.cdg(h, x, y, r=1.8)
        r = e.di_en(z) / 2
        h.texto(*v.h_xy(r * (0.42 if not oper else 0.72), z), f"{z:.0f} {texto}", alto=1.8, ang=eje(v),
                ancla="cm", etiqueta=f"cdg.{'op' if oper else 'vacio'}")


_NOMBRES_FONDO = {"ellipsoidal_2_1": ("2:1 ELLIP. HEAD", "FONDO ELÍPTICO 2:1"),
                  "hemispherical": ("HEMISPH. HEAD", "FONDO SEMIESFÉRICO"),
                  "torispherical_asme": ("F&D TORISPH. HEAD", "FONDO TORIESFÉRICO"),
                  "torispherical_80_10": ("TORISPH. 80/10 HEAD", "FONDO TORIESFÉRICO 80/10"),
                  "klopper": ("KLÖPPER HEAD", "FONDO KLÖPPER"),
                  "korbbogen": ("KORBBOGEN HEAD", "FONDO KORBBOGEN"),
                  "conical": ("CONICAL HEAD", "FONDO CÓNICO")}


def _rotulos(h: Hoja, e: Equipo, v: Vista, d: _Dibujo) -> None:
    """Diámetros interiores, espesores, cono y chapado, dentro del contorno y en huecos entre bandejas."""
    for i, (z0, z1, t) in enumerate(e.z_tramos()):
        zm = (z0 + z1) / 2
        if t.tipo == "cone":
            alfa = math.degrees(math.atan(abs(t.di - t.di_arriba) / 2 / t.largo))
            h.texto(*v.h_xy(e.ro_en(zm) * 0.3, zm), f"CONE {t.espesor:.0f} THK.", alto=2.0, ang=eje(v),
                    ancla="cm", etiqueta=f"tramo.{i}.espesor")
            h.texto(*v.h_xy(-e.ro_en(zm) * 0.3, zm), f"α = {alfa:.2f}°", alto=2.0, ancla="cm", ang=eje(v),
                    etiqueta=f"tramo.{i}.alfa")
            continue
        za = _hueco(e, z0, z1, zm)
        zb = _hueco(e, z0, z1, zm + 1500, evitar=za)
        h.texto(*v.h_xy(-t.di / 2 * 0.5, za), f"I.D. Ø {t.di:.0f}", alto=2.2, ang=transversal(v), ancla="cm",
                etiqueta=f"tramo.{i}.di")
        esp = f"{t.espesor:.0f}+{t.chapado:.0f} CLAD THK." if t.chapado else f"{t.espesor:.0f} THK."
        h.texto(*v.h_xy(t.di / 2 * 0.6, zb), esp, alto=2.0, ang=transversal(v), ancla="cm",
                etiqueta=f"tramo.{i}.espesor")


def _llamadas_extremos(h: Hoja, e: Equipo, v: Vista, caja) -> None:
    """Rótulos de fondos, faldón, anillo base e ignifugado, apilados fuera del equipo (como en un GA)."""
    x0, y0, x1, y1 = caja
    cy = v.h_xy(0, 0)[1]
    alto = 2.0
    # fondo superior: a la izquierda (o arriba si el equipo está de pie)
    f = e.fondo_sup
    n = _NOMBRES_FONDO.get(f.tipo.value, (f.tipo.value.upper(), ""))
    prof = e.prof_fondo(True)
    pa = v.h_xy(-e.di_sup / 2 * 0.55, e.tl_tl + prof * 0.72)
    if v.giro:
        tx, ty = x0 - 4, cy + 26
        cotas.llamada(h, [pa, (tx + 4, ty), (tx, ty)], f"{n[0]} ({f.espesor:.0f} MIN.)", alto=alto, color=NEGRO,
                      etiqueta="fondo.sup")
        h.texto(tx - 1, ty + 3.4, f"{n[1]} ({f.espesor:.0f} MÍN.)", alto=1.8, ancla="dm")
    filas: list[tuple[tuple[float, float], str, str | None, str | None]] = []
    f = e.fondo_inf
    n = _NOMBRES_FONDO.get(f.tipo.value, (f.tipo.value.upper(), ""))
    filas.append((v.h_xy(e.di_inf / 2 * 0.5, -e.prof_fondo(False) * 0.75), f"{n[0]} ({f.espesor:.0f} MIN.)",
                  f"{n[1]} ({f.espesor:.0f} MÍN.)", "fondo.inf"))
    if e.faldon:
        fa = e.faldon
        ro = (fa.od or 0) / 2
        filas.append((v.h_xy(ro, -fa.altura * 0.45), f"SKIRT {fa.espesor:.0f} THK. ({fa.material})",
                      "FALDÓN", "faldon.espesor"))
        if fa.ignifugado:
            filas.append((v.h_xy(ro + fa.ignifugado, -fa.altura * 0.75),
                          f"FIREPROOFING {fa.ignifugado:.0f} IN / {fa.ignifugado:.0f} OUT", "IGNIFUGADO", None))
        acc = [a for a in fa.aberturas if a.tipo == "access"]
        if acc:
            a0 = acc[0]
            s = math.sin(math.radians(a0.orient - 0.0))
            filas.append((v.h_xy(-ro * 0.6, -fa.altura + a0.z), f"ACCESS OPENING Ø{a0.diametro:.0f} "
                          f"({', '.join(a.marca for a in acc)})", "BOCA DE ACCESO", None))
        filas.append((v.h_xy(-fa.anillo_od / 2, -fa.altura + fa.anillo_espesor / 2),
                      f"BASE RING {fa.anillo_espesor:.0f} THK. ({fa.material_anillo})", "ANILLO BASE", "faldon.anillo"))
        filas.append((v.h_xy(0, -fa.altura), f"B.O.B.R. {_cota_tl(-fa.altura)}", None, "faldon.bobr"))
    if v.giro:
        tx = x1 + 6
        ys = [cy - 34 + k * 11 for k in range(len(filas))]
        for (p, t1, t2, et), ty in zip(filas, ys):
            cotas.llamada(h, [p, (tx - 3, ty), (tx, ty)], t1, alto=alto, color=NEGRO, etiqueta=et)
            if t2:
                h.texto(tx + 1, ty + 3.4, t2, alto=1.7, ancla="im")


def _cadena_h(h: Hoja, puntos: list[tuple[float, float]], y: float, textos: list[str], *,
              etiquetas: list[str | None] | None = None, alto=2.2) -> None:
    """Cadena de cotas horizontales a la altura ``y``, con líneas de referencia desde cada punto."""
    etiquetas = etiquetas or [None] * len(textos)
    for (px, py) in puntos:
        s = 1 if py > y else -1
        h.linea(px, py - s * 1.0, px, y - s * 1.5, grosor=MUY_FINA, color=AZUL)
    for k, t in enumerate(textos):
        (xa, _), (xb, _) = puntos[k], puntos[k + 1]
        a, b = (xa, y), (xb, y)
        if xa > xb:
            a, b = b, a
        cotas.cota(h, a, b, 0.0, t, alto=alto, extension=False, etiqueta=etiquetas[k])


def _cotas_generales(h: Hoja, e: Equipo, v: Vista, caja, filas_arriba: int, filas_abajo: int) -> None:
    """Tramos, TL-TL, faldón, chapado y cadena de bandejas (solo para la columna tumbada)."""
    if not v.giro:
        return
    x0, y0, x1, y1 = caja
    ya = y0 - 6 - filas_arriba * 7.5 - 3
    def borde_sup(z):  # punto del contorno superior en la hoja
        return v.h_xy(e.ro_en(min(max(z, 0), e.tl_tl)), z)
    zs = [0.0] + [z1 for _, z1, _ in e.z_tramos()]
    _cadena_h(h, [borde_sup(z) for z in zs], ya, [f"{t.largo:.0f}" for t in e.tramos],
              etiquetas=[f"tramo.{i}.largo" for i in range(len(e.tramos))])
    yb = ya - 8
    pts = [borde_sup(0.0), borde_sup(e.tl_tl)]
    _cadena_h(h, pts, yb, [f"{e.tl_tl:.0f} T.L. TO T.L."], etiquetas=["tl_tl"])
    if e.faldon:
        pb = v.h_xy(e.faldon.od / 2 if e.faldon.od else e.ro_en(0), -e.faldon.altura)
        _cadena_h(h, [pb, borde_sup(0.0)], yb, [f"{e.faldon.altura:.0f}"], etiquetas=["faldon.altura"])
    clad = [t for t in e.tramos if t.chapado]
    if clad:
        zc = sum(t.largo for t in e.tramos if t.chapado)
        yc = yb - 8
        _cadena_h(h, [borde_sup(0.0), borde_sup(zc), borde_sup(e.tl_tl)], yc,
                  [f"{zc:.0f} CLADDED SECTION", f"{e.tl_tl - zc:.0f} UNCLADDED SECTION"])
        xm0 = (borde_sup(0.0)[0] + borde_sup(zc)[0]) / 2
        xm1 = (borde_sup(zc)[0] + borde_sup(e.tl_tl)[0]) / 2
        h.texto(xm0, yc - 5.5, f"{clad[0].material} + {clad[0].material_chapado} ({clad[0].chapado:.0f} CLAD)",
                alto=2.0, ancla="cb")
        h.texto(xm1, yc - 5.5, e.tramos[-1].material, alto=2.0, ancla="cb")
    # cadena de bandejas por debajo, agrupando pasos iguales: «3050 (5 x 610)»
    if e.bandejas:
        yd = y1 + 8 + filas_abajo * 7.5 + 3
        cortes = sorted({e.tl_tl, 0.0, *[bd.z for bd in e.bandejas]}, reverse=True)
        def borde_inf(z):
            return v.h_xy(-e.ro_en(min(max(z, 0), e.tl_tl)), z)
        grupos: list[tuple[float, float, int, float]] = []  # (z_ini, z_fin, n, paso)
        for a, b in zip(cortes, cortes[1:]):
            paso = round(a - b)
            if grupos and grupos[-1][3] == paso and grupos[-1][2] >= 1 and _es_bandeja(e, a) and _es_bandeja(e, b):
                z_ini, _, n, _ = grupos[-1]
                grupos[-1] = (z_ini, b, n + 1, paso)
            else:
                grupos.append((a, b, 1, paso))
        puntos = [borde_inf(grupos[0][0])] + [borde_inf(g[1]) for g in grupos]
        textos = [f"{g[2] * g[3]:.0f} ({g[2]} x {g[3]:.0f})" if g[2] > 1 else f"{g[3]:.0f}" for g in grupos]
        _cadena_h(h, puntos, yd, textos, alto=2.0)


def _es_bandeja(e: Equipo, z: float) -> bool:
    return any(abs(bd.z - z) < 1 for bd in e.bandejas)


def _etiquetas_boquillas(h: Hoja, e: Equipo, v: Vista, d: _Dibujo, caja) -> tuple[int, int]:
    """Etiquetas «+cota TO T.L. [marca]» en filas a cada lado del equipo, con su línea de llamada."""
    x0, y0, x1, y1 = caja
    alto = 2.3
    grupos: dict[tuple[int, int], list[Boquilla]] = {}
    for b in e.boquillas:
        if b.marca not in d.caras:
            continue
        cx, cy = d.caras[b.marca]
        if b.ubicacion == "shell" or b.direccion == "codo":
            zc = b.z
        else:
            zc = e.z_cara(b)
        s, _ = d.lat(b.orient)
        if b.ubicacion == "top_head":
            lado = 1 if s >= 0 else -1
        elif b.ubicacion == "bottom_head" and b.direccion != "codo":
            lado = -1 if s <= 0 else 1
        else:
            lado = 1 if s > 0.05 else (-1 if s < -0.05 else (1 if b.orient < 180 else -1))
        grupos.setdefault((lado, round(zc)), []).append(b)
    # lado de la hoja: con giro=90 el lado +x del modelo queda arriba
    items: dict[int, list[tuple[Etiqueta, list[Boquilla], float]]] = {1: [], -1: []}
    for (lado, zc), bs in grupos.items():
        bs.sort(key=lambda b: b.marca)
        texto = _cota_tl(zc)
        ancho = h.ancho_texto(texto, alto) + 2 + sum(h.ancho_texto(b.marca, alto) + 5.5 for b in bs)
        sx = sum(d.caras[b.marca][0] for b in bs) / len(bs)
        items[lado].append((Etiqueta(f"{lado}:{zc}", sx, ancho), bs, zc))
    for lado, lista in items.items():
        empaquetar([it for it, _, _ in lista], hueco=3.0, max_filas=6, desplazamiento_max=25)
        for it, bs, zc in lista:
            base = (y0 - 6 - it.fila * 7.5) if lado == 1 else (y1 + 8 + it.fila * 7.5)
            texto = _cota_tl(zc)
            wt = h.ancho_texto(texto, alto)
            xa = it.s_final - it.ancho / 2
            h.texto(xa, base, texto, alto=alto, ancla="im", color=AZUL, etiqueta=f"cota.{'+'.join(b.marca for b in bs)}")
            xb = xa + wt + 2.5
            for b in bs:
                wb = S.globo_hex(h, xb + h.ancho_texto(b.marca, alto) / 2 + 2, base, b.marca, alto=alto,
                                 etiqueta=f"marca.{b.marca}")
                cxh = xb + h.ancho_texto(b.marca, alto) / 2 + 2
                # llamada desde el hexágono a la cara de brida
                fx, fy = d.caras[b.marca]
                yb = base + (alto * 1.25 if lado == 1 else -alto * 1.25)
                codo_y = yb + (2.0 if lado == 1 else -2.0)
                h.polilinea([(cxh, yb), (cxh, codo_y), (fx, fy)], grosor=MUY_FINA, color=AZUL)
                h.circulo(fx, fy, 0.45, grosor=MUY_FINA, color=AZUL, relleno=AZUL)
                if b.marca in d.nubes:
                    S.nube(h, xa - 2, base - 4.5, xb + h.ancho_texto(b.marca, alto) + 6, base + 4.5)
                    S.triangulo_rev(h, xb + h.ancho_texto(b.marca, alto) + 9, base - 5, h_rev(e))
                xb += h.ancho_texto(b.marca, alto) + 5.5
    usadas = {lado: (max((it.fila for it, _, _ in lista), default=-1) + 1) for lado, lista in items.items()}
    return usadas[1], usadas[-1]


def h_rev(e: Equipo) -> str:
    return e.rev


__all__ = ["alzado", "Alzado"]

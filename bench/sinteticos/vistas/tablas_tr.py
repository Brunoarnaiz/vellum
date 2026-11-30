"""Tablas de un GA de columna al estilo de una EPC española: bilingües, con coma decimal y doble unidad.

Los números salen del modelo (``Equipo``): presión en kg/cm² con los bar entre paréntesis, volumen en m³ con los
litros, pesos calculados, MAWP y prueba hidráulica por UG-27/UG-99, cargas en boquillas proporcionales al tamaño.
"""
from __future__ import annotations

import math
import re

from ..lienzo.hoja import AZUL, FINA, MEDIA, NEGRO, ROJO, Hoja
from ..lienzo.tablas import Celda, tabla
from ..modelo import Boquilla, Equipo, fraccion_nps

KGCM2 = 1.019716  # kg/cm² por bar


def coma(v: float, dec: int = 2) -> str:
    s = f"{v:.{dec}f}".rstrip("0").rstrip(".") if dec else f"{v:.0f}"
    return s.replace(".", ",")


def presion(bar: float) -> str:
    """«6,63 (6,5)»: kg/cm² y, entre paréntesis, bar."""
    return f"{coma(bar * KGCM2, 2)} ({coma(bar, 2)})"


def _c(t, **kw) -> Celda:
    return Celda(str(t), **kw)


def datos_diseno(h: Hoja, e: Equipo, x: float, y: float, ancho: float, *, nubes: set[str]) -> tuple[float, float]:
    d = e.diseno
    w = [ancho * 0.36, ancho * 0.2, ancho * 0.1, ancho * 0.34]
    U = "kg/cm² (bar)"
    hidro_taller = e.p_prueba()
    altura = (e.tl_tl + e.prof_fondo(True) + e.prof_fondo(False)) / 1000
    hidro_campo = round(hidro_taller - 1000 * 9.81 * altura / 1e5, 1)
    vol = e.volumen_interior()
    filas = [
        [_c("", span=1), _c("VESSEL", negrita=True), _c("UNITS", negrita=True), _c("")],
        ["CLIENT REFERENCE", _c(e.tag, etiqueta="dd.tag"), "", "REFERENCIA CLIENTE"],
        ["DESCRIPTION", _c(e.denominacion, etiqueta="dd.titulo"), "", "DESCRIPCIÓN"],
        ["DESIGN CODE", _c(d.codigo, etiqueta="dd.codigo"), "", "CÓDIGO DE DISEÑO"],
        ["SERVICE", d.servicio, "", "SERVICIO"],
        ["FATIGUE LOADS", "N/A", "", "CARGAS A FATIGA"],
        ["INTERNAL DESIGN PRESSURE", _c(presion(d.p_int), etiqueta="dd.p_int",
                                        color=ROJO if "p_int" in nubes else None), U, "PRESIÓN INTERIOR DE DISEÑO"],
        ["INTERNAL DESIGN TEMPERATURE", _c(coma(d.t_diseno, 1), etiqueta="dd.t_diseno",
                                           color=ROJO if "t_diseno" in nubes else None), "ºC",
         "TEMPERATURA DE DISEÑO A PRESIÓN INTERIOR"],
        ["EXTERNAL DESIGN PRESSURE", d.p_ext, U, "PRESIÓN EXTERIOR DE DISEÑO"],
        ["EXTERNAL DESIGN TEMPERATURE", coma(d.t_diseno, 1), "ºC", "TEMPERATURA DE DISEÑO A PRESIÓN EXTERIOR"],
        ["MINIMUM DESIGN METAL TEMPERATURE", _c(f"{coma(d.mdmt, 1)}ºC at {coma(d.p_int * KGCM2)}", etiqueta="dd.mdmt"),
         "kg/cm²", "TEMPERATURA DE DISEÑO MÍNIMA DEL METAL"],
        ["MAXIMUM ALLOWABLE WORKING PRESSURE", _c(presion(e.mawp()), etiqueta="dd.mawp"), U, "PRESIÓN MÁXIMA DE TRABAJO"],
        ["TEMPERATURE FOR MAWP", coma(d.t_diseno, 1), "ºC", "TEMPERATURA DE MAWP"],
        ["HYDROSTATIC TEST PRESSURE WORKSHOP", _c(presion(hidro_taller), etiqueta="dd.p_prueba"), U,
         "PRESIÓN DE PRUEBA HIDRÁULICA TALLER"],
        ["HYDROSTATIC TEST PRESSURE FIELD", presion(hidro_campo), U, "PRESIÓN DE PRUEBA HIDRÁULICA CAMPO"],
        ["FLUID", _c(d.fluido, etiqueta="dd.fluido"), "", "FLUIDO"],
        ["SHELL AND HEADS CORROSION", _c(f"{coma(d.corrosion, 1)} (NO CLAD) / 0 (CLAD)", etiqueta="dd.ca"), "mm",
         "CORROSIÓN CUERPO Y FONDOS"],
        ["SKIRT CORROSION", "1,5", "mm", "CORROSIÓN FALDÓN"],
        ["ANCHOR BOLTS CORROSION", "3 (DIA)", "mm", "CORROSIÓN PERNOS ANCLAJE"],
        ["REMOVABLE INTERNAL CORROSION", "1,6 (EACH FACE)", "mm", "CORROSIÓN INTERNOS DESMONTABLES"],
        ["WELDED INTERNAL CORROSION", coma(d.corrosion, 1), "mm", "CORROSIÓN INTERNOS SOLDADOS"],
        ["VOLUME", _c(f"{coma(vol, 1)} ({vol * 1000:.0f})", etiqueta="dd.volumen"), "m³ (l)", "VOLUMEN"],
        ["RADIOGRAPHIC EXAMINATION", d.radiografia, "", "EXAMEN RADIOGRÁFICO"],
        ["JOINT EFFICIENCY", _c(coma(d.eficiencia, 2), etiqueta="dd.eficiencia"), "", "EFICIENCIA DE UNIÓN"],
        ["OPERATING PRESSURE", _c(presion(d.p_op), etiqueta="dd.p_op"), U, "PRESIÓN DE OPERACIÓN"],
        ["OPERATING TEMPERATURE", _c(coma(d.t_op, 1), etiqueta="dd.t_op"), "ºC", "TEMPERATURA DE OPERACIÓN"],
        ["POST WELD HEAT TREATMENT", "YES" if d.pwht else "NO", "", "TRATAMIENTO TÉRMICO POST SOLDADURA"],
        ["MATERIAL IMPACT TEST", "NO", "", "IMPACTOS A LOS MATERIALES"],
        ["ASME STAMP", "NO", "", "ESTAMPADO ASME"],
        ["CE STAMP (PED DIRECTIVE 2014/68)", "YES", "", "MARCADO CE (PED DIRECTIVA 2014/68)"],
        ["PED CATEGORY / MODULE", d.categoria_ped, "", "PED CATEGORÍA / MÓDULO"],
        ["PAINT", d.pintura, "", "PINTURA"],
        ["INSULATION", d.aislamiento, "", "AISLAMIENTO"],
        ["FIREPROOFING", d.ignifugado, "", "IGNIFUGADO"],
        ["SEISMIC LOADS", d.sismo, "", "CARGAS DE SISMO"],
        ["WIND LOADS", f"{d.viento} - BASIC WIND SPEED 45 m/s, C", "", "CARGAS DE VIENTO"],
    ]
    filas = [[c if isinstance(c, Celda) else Celda(c, alin="i" if j in (0, 3) else "c") for j, c in enumerate(f)]
             for f in filas]
    return tabla(h, x, y, w, filas, alto_fila=3.35, alto_texto=1.55, titulo="DESIGN DATA / DATOS DE DISEÑO",
                 alto_titulo=4.5)


def cargas_base(h: Hoja, e: Equipo, x: float, y: float, ancho: float) -> tuple[float, float]:
    p = e.pesos()
    alto = (e.faldon.altura if e.faldon else 0) + e.tl_tl + e.prof_fondo(True)
    d_ef = (e.di_inf + 2 * e.tramos[0].espesor + 2 * e.diseno.aislamiento_mm) / 1000
    q = 0.613 * 45 ** 2
    v_viento = q * d_ef * alto / 1000 * 0.75
    m_viento = v_viento * alto / 1000 * 0.55
    filas = [[_c("", span=1), _c("SEISMIC", span=2, negrita=True), _c("WIND", span=2, negrita=True)],
             ["", "V (N)", "M (N x m)", "V (N)", "M (N x m)"]]
    for nombre, clave in (("EMPTY / VACÍO", "empty"), ("OPERATING / OPERACIÓN", "operating"),
                          ("UPSET CONDITION / CONDICIÓN UPSET", "operating"), ("HYDRAULIC TEST / PRUEBA HIDRÁULICA", "test")):
        w = p[clave] * 9.81
        vs = 0.12 * w
        ms = vs * alto / 1000 * 0.62
        viento = (v_viento if clave != "test" else v_viento * 0.3)
        filas.append([Celda(nombre, alin="i"), f"{vs:.0f}", f"{ms:.0f}", f"{viento:.0f}",
                      f"{(m_viento if clave != 'test' else m_viento * 0.3):.0f}"])
    w = [ancho * 0.36, ancho * 0.16, ancho * 0.16, ancho * 0.16, ancho * 0.16]
    return tabla(h, x, y, w, filas, alto_fila=3.4, alto_texto=1.55,
                 titulo="LOADS AT BASE OF SUPPORT (UNFACTORED) / CARGAS EN LA BASE (SIN FACTORIZAR)", alto_titulo=4.5)


def pesos(h: Hoja, e: Equipo, x: float, y: float, ancho: float, *, nubes: set[str]) -> tuple[float, float]:
    p = e.pesos()
    rojo = ROJO if nubes else None
    filas = [
        [Celda("Fabrication Weight (Kg):", alin="i"), _c(p["fabrication"], etiqueta="peso.fabricacion", color=rojo),
         Celda("Shell + Heads + Nozzles + Supports + Internal Welded Attachments + Clips", alin="i")],
        [Celda("Transport Weight (Kg):", alin="i"), _c(p["transport"], etiqueta="peso.transporte", color=rojo),
         Celda("Fabrication Weight + Transport Saddles + Appurtenances", alin="i")],
        [Celda("Lifting Weight (Kg):", alin="i"), _c(p["lifting"], etiqueta="peso.izado", color=rojo),
         Celda("Empty Weight + Fireproofing", alin="i")],
        [Celda("Empty Weight (Kg):", alin="i"), _c(p["empty"], etiqueta="peso.vacio", color=rojo),
         Celda("Fabrication Weight + Trays + Removable Internals", alin="i")],
        [Celda("Operating Weight (Kg):", alin="i"), _c(p["operating"], etiqueta="peso.operacion", color=rojo),
         Celda("Lifting Weight + Operating Liquid (up to N.L.L.)", alin="i")],
        [Celda("Field Hydrotest Weight (Kg):", alin="i"), _c(p["test"], etiqueta="peso.prueba", color=rojo),
         Celda("Empty Weight + Full of Water", alin="i")],
    ]
    w = [ancho * 0.3, ancho * 0.14, ancho * 0.56]
    return tabla(h, x, y, w, filas, alto_fila=3.6, alto_texto=1.6, titulo="WEIGHT & CAPACITY / PESOS Y CAPACIDAD",
                 alto_titulo=4.5)


def materiales(h: Hoja, e: Equipo, x: float, y: float, ancho: float) -> tuple[float, float]:
    clad = next((t for t in e.tramos if t.chapado), None)
    env = e.tramos[-1].material + (f" / {clad.material} + {clad.material_chapado}" if clad else "")
    filas = [
        ["HEADS", f"{e.fondo_sup.material} / {e.fondo_inf.material}", "FONDOS"],
        ["SHELL", env, "CUERPO"],
        ["FORGINGS", f"{e.material_boquillas} / SA-182 F316L (CLADDED SECTION)", "FORJAS"],
        ["PIPES", f"{e.material_tubo} / SA-312 TP316L", "TUBERÍA"],
        ["ELBOWS", "SA-234 WPB", "CODOS"],
        ["NOZZLE FLANGES", f"{e.material_boquillas} / SA-182 F316L", "BRIDAS DE CONEXIONES"],
        ["EXTERNAL ATTACHMENT", "SA-516 Gr.70N", "ELEMENTOS EXTERNOS SOLDADOS"],
        ["INTERNAL SUPPORT RINGS", f"{e.material_internos} / SA-516 Gr.70N", "ANILLOS SOPORTE INTERNOS"],
        ["INTERNAL PIPE", "SA-312 TP316L", "TUBERÍA INTERNA"],
        ["MAIN FLANGES GASKETS", "SS316L SPIRAL WOUND GRAPHITE FILLED, CS OUTER RING", "JUNTAS BRIDAS PRINCIPALES"],
        ["INTERNAL GASKETS", "PTFE", "JUNTAS BRIDAS INTERNAS"],
        ["MAIN FLANGES BOLTS", "SA-193 Gr.B7M", "PERNOS BRIDAS PRINCIPALES"],
        ["MAIN FLANGES NUTS", "SA-194 Gr.2HM", "TUERCAS BRIDAS PRINCIPALES"],
        ["INTERNAL BOLTS / NUTS", "SS", "PERNOS / TUERCAS INTERNOS"],
        ["SKIRT", e.faldon.material if e.faldon else "-", "FALDÓN"],
        ["BASE RING AND CHAIR", e.faldon.material_anillo if e.faldon else "-", "ANILLO FALDÓN"],
        ["ANCHOR BOLTS (BY OTHERS)", "S355JR", "PERNOS DE ANCLAJE (POR OTROS)"],
    ]
    filas = [[Celda(a, alin="i"), Celda(b), Celda(c, alin="i")] for a, b, c in filas]
    w = [ancho * 0.27, ancho * 0.46, ancho * 0.27]
    return tabla(h, x, y, w, filas, alto_fila=3.35, alto_texto=1.5,
                 titulo="MATERIAL SPECIFICATION / ESPECIFICACIÓN DE MATERIALES", alto_titulo=4.5)


def _cargas_boquilla(b: Boquilla) -> tuple[float, ...]:
    f = 160.0 * b.nps ** 1.55 * (b.clase / 150) ** 0.35
    m = f * b.nps * 0.021 / 1000 * 1.0
    return (round(f), round(f * 1.22), round(f * 1.22), round(m, 2), round(m, 2), round(m * 1.42, 2))


def cargas_boquillas(h: Hoja, e: Equipo, x: float, y: float, ancho: float) -> tuple[float, float]:
    filas = [[Celda("NOZZLE", negrita=True), "±FA", "±FC", "±FL", "±MC", "±ML", "±MT"],
             ["", "N", "N", "N", "kN·m", "kN·m", "kN·m"]]
    for b in e.boquillas:
        if b.nps >= 6 and not b.marca.startswith("M") and b.ubicacion == "shell":
            fa, fc, fl, mc, ml, mt = _cargas_boquilla(b)
            filas.append([b.marca, fa, fc, fl, coma(mc), coma(ml), coma(mt)])
    w = [ancho * 0.16] + [ancho * 0.14] * 6
    x1, y1 = tabla(h, x, y, w, filas, alto_fila=3.3, alto_texto=1.55,
                   titulo="NOZZLE LOADS / CARGAS EN BOQUILLAS", alto_titulo=4.5)
    h.texto(x, y1 + 3, "NOZZLE LOADS SHOWN ON THIS TABLE CORRESPOND TO DESIGN LOADS.", alto=1.5)
    h.texto(x, y1 + 5.6, "FORCES AND MOMENTS ARE APPLIED ON NOZZLE INTERSECTION WITH SHELL.", alto=1.5)
    return x1, y1 + 6


def _clave_grupo(b: Boquilla) -> tuple:
    return (b.nps, b.clase, b.tipo, b.cara, b.norma, b.sch, b.proyeccion, b.servicio, b.observaciones, b.ubicacion)


def _rango(marcas: list[str]) -> str:
    """M1, M2, M3 → «M1-3»; con huecos, «M1-3, M5»."""
    m = [re.match(r"([A-Z]+)(\d+)", x) for x in marcas]
    if not all(m) or len({g.group(1) for g in m}) > 1:
        return ", ".join(marcas)
    pref = m[0].group(1)
    nums = sorted(int(g.group(2)) for g in m)
    trozos, ini, prev = [], nums[0], nums[0]
    for n in nums[1:] + [None]:
        if n is not None and n == prev + 1:
            prev = n
            continue
        trozos.append(f"{pref}{ini}" + (f"-{prev}" if prev != ini else ""))
        if n is not None:
            ini = prev = n
    return ", ".join(trozos)


def filas_boquillas(e: Equipo) -> list[tuple[str, list[Boquilla]]]:
    """Filas de la tabla: agrupa boquillas idénticas (marca de grupo explícita o rango de marcas)."""
    grupos: dict[tuple, list[Boquilla]] = {}
    orden: list[tuple] = []
    for b in e.boquillas:
        k = ("G", b.grupo) if b.grupo else _clave_grupo(b)
        if k not in grupos:
            grupos[k] = []
            orden.append(k)
        grupos[k].append(b)
    out = []
    for k in orden:
        bs = grupos[k]
        etiqueta = bs[0].grupo if bs[0].grupo else _rango([b.marca for b in bs])
        out.append((etiqueta, bs))
    def clave(item):
        m = re.match(r"([A-Z]+)(\d+)", item[1][0].marca)
        return (m.group(1), int(m.group(2))) if m else (item[1][0].marca, 0)
    return sorted(out, key=clave)


_CAB = ["NOZZLE", "QUANTITY", "NOMINAL\nSIZE", "TYPE", "FACE", "FLANGE\nSTANDARD", "RATING", "SCHEDULE\nTHICKNESS",
        "PROJECTION", "DESCRIPTION", "REMARKS"]


def boquillas(h: Hoja, e: Equipo, x: float, y: float, ancho: float, *, nubes: set[str]) -> tuple[float, float]:
    w = [0.085, 0.07, 0.06, 0.07, 0.045, 0.07, 0.055, 0.08, 0.075, 0.2, 0.19]
    w = [ancho * f / sum(w) for f in w]
    cab = [Celda(t, negrita=True) for t in _CAB]
    filas = [cab]
    for etiqueta, bs in filas_boquillas(e):
        b = bs[0]
        proy = f"{b.proyeccion:.0f}"
        if b.direccion == "codo":
            proy = "SEE DWG"
        rojo = ROJO if any(x.marca in nubes for x in bs) else None
        filas.append([
            Celda(etiqueta, etiqueta=f"tabla.marca.{etiqueta}", color=rojo),
            Celda(str(sum(x.cantidad for x in bs)), color=rojo),
            Celda(fraccion_nps(b.nps), etiqueta=f"tabla.tamano.{etiqueta}", color=rojo),
            Celda(f"{b.tipo}{b.cara}", color=rojo),
            Celda(b.cara, color=rojo),
            Celda(b.norma, color=rojo),
            Celda(f"#{b.clase}", etiqueta=f"tabla.clase.{etiqueta}", color=rojo),
            Celda(f"SCH {b.sch}" if b.sch not in ("STD", "XS") else b.sch, color=rojo),
            Celda(proy, etiqueta=f"tabla.proy.{etiqueta}", color=rojo),
            Celda(b.servicio, alin="i", etiqueta=f"tabla.servicio.{etiqueta}", color=rojo),
            Celda(b.observaciones, alin="i", color=rojo),
        ])
    filas.append([Celda(t, negrita=True) for t in _CAB])
    altos = [6.0] + [3.3] * (len(filas) - 2) + [6.0]
    return tabla(h, x, y, w, filas, alto_texto=1.5, altos=altos,
                 titulo="NOZZLE SCHEDULE / TABLA DE CONEXIONES", alto_titulo=4.5)


def notas(h: Hoja, e: Equipo, x: float, y: float, ancho: float) -> tuple[float, float]:
    h.texto(x + ancho / 2, y + 3, "GENERAL NOTES / NOTAS GENERALES", alto=2.2, ancla="cm", fuente="narb")
    h.linea(x, y + 5.5, x + ancho, y + 5.5, grosor=FINA)
    yy = y + 9
    col = ancho / 2 - 2
    for i, (en, es) in enumerate(e.notas, 1):
        l_en = _partir(h, f"{i}.- {en}", col, 1.55)
        l_es = _partir(h, f"{i}.- {es}", col, 1.55)
        n = max(len(l_en), len(l_es))
        h.parrafo(x + 1, yy, l_en, alto=1.55, interlinea=1.5)
        h.parrafo(x + ancho / 2 + 1, yy, l_es, alto=1.55, interlinea=1.5)
        yy += n * 1.55 * 1.5 + 1.2
    simbolos = [("WELD SEAM NUMBER", "NÚMERO DE CORDÓN DE SOLDADURA", "◇"), ("MARK OF BILL OF MATERIALS",
                "MARCA DE LISTA DE MATERIALES", "○"), ("REVISION NUMBER", "NÚMERO DE REVISIÓN", "△"),
                ("NOZZLE MARK (HEXAGON)", "MARCA DE CONEXIÓN (HEXÁGONO)", "")]
    for en, es, sim in simbolos:
        h.texto(x + 1, yy, f"- {en} {sim}", alto=1.55)
        h.texto(x + ancho / 2 + 1, yy, f"- {es} {sim}", alto=1.55)
        yy += 1.55 * 1.6
    h.rect(x, y, x + ancho, yy + 1, grosor=FINA)
    return x + ancho, yy + 1


def _partir(h: Hoja, s: str, ancho: float, alto: float) -> list[str]:
    palabras = s.split()
    lineas, actual = [], ""
    for p in palabras:
        prueba = f"{actual} {p}".strip()
        if h.ancho_texto(prueba, alto) <= ancho or not actual:
            actual = prueba
        else:
            lineas.append(actual)
            actual = "    " + p
    if actual:
        lineas.append(actual)
    return lineas


def documentos(h: Hoja, e: Equipo, x: float, y: float, ancho: float) -> tuple[float, float]:
    base = e.numero_plano.rsplit("-", 2)[0]
    titulos = ["GENERAL ARRANGEMENT WITH DIMENSIONS AND LOADING DATA", "SHELL DRAWING", "NOZZLE DRAWING",
               "MANHOLE COVER & DAVIT DRAWING", "SKIRT DRAWING", "SKIRT DETAIL DRAWING", "INTERNALS DRAWING",
               "INTERNALS DETAIL DRAWING", "PLATFORM AND LADDER CLIPS DRAWING", "INSULATION SUPPORTS DRAWING",
               "NAMEPLATE DRAWING", "TRANSPORT DRAWING"]
    filas = [[Celda("DOCUMENT TITLE / TÍTULO DEL DOCUMENTO", negrita=True), Celda("Nº DOC.", negrita=True)]]
    for i, t in enumerate(titulos, 1):
        filas.append([Celda(t, alin="i"), f"{base}-DW-{i:03d}"])
    return tabla(h, x, y, [ancho * 0.72, ancho * 0.28], filas, alto_fila=3.0, alto_texto=1.4)

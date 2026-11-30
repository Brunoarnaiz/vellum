"""SYN-C-1101 · regenerador de amina (columna sobre faldón, dos diámetros con cono de transición).

Equipo original para el banco: no copia ningún plano real, pero tiene la densidad de un GA de columna de una EPC.
Cosas que ponen a prueba al pipeline, a propósito:

* dos diámetros y un cono (``shell.sections``), con el tramo inferior chapado (Ø interior sobre el chapado);
* boquilla de fondo con codo interior que sale por el faldón (N4: la cara de brida está a -1450 y a 135°);
* boquillas de fondo descentradas (V1, S1 arriba; D1 abajo) y una boquilla sobre el cono (P2);
* instrumentos agrupados en la tabla («L1-3-5», «L2-4-6») pero con orientaciones distintas en planta;
* bocas de hombre con pescante en huecos de bandeja ampliados, muñones de izado y orejeta de volteo;
* plataformas «by others» que solo se ven en trazo fantasma.
"""
from __future__ import annotations

from vellum.core.contrato.esquema import EquipmentType, HeadType

from ..modelo import (Abertura, Accesorio, Bandeja, Boquilla, Convenciones, Diseno, Equipo, Faldon, Fondo,
                      Plataforma, Tramo)

_NOTAS = [
    ("NUMBER REQUIRED: ONE (1).", "CANTIDAD DE EQUIPOS: UNO (1)."),
    ("DIMENSIONS IN mm UNLESS OTHERWISE SPECIFIED.", "COTAS EN mm SALVO INDICACIÓN EN CONTRA."),
    ("ALL THICKNESSES SHOWN ARE MINIMUM AFTER FORMING.", "LOS ESPESORES INDICADOS SON MÍNIMOS TRAS CONFORMADO."),
    ("SHELL NOZZLE PROJECTIONS ARE FROM VESSEL CENTERLINE TO FLANGE FACE; HEAD NOZZLE PROJECTIONS FROM THE "
     "TANGENT LINE TO FLANGE FACE.",
     "PROYECCIONES DE BOQUILLAS DE VIROLA DESDE EL EJE A LA CARA DE BRIDA; LAS DE FONDO, DESDE LA LÍNEA DE "
     "TANGENCIA A LA CARA DE BRIDA."),
    ("ALL ELEVATIONS REFER TO BOTTOM TANGENT LINE (B.T.L.) UNLESS NOTED.",
     "TODAS LAS COTAS SE REFIEREN A LA LÍNEA DE TANGENCIA INFERIOR SALVO INDICACIÓN."),
    ("FLANGE BOLT HOLES SHALL STRADDLE THE PRINCIPAL CENTERLINES.",
     "LOS TALADROS DE BRIDAS SE SITUARÁN DESFASADOS RESPECTO A LOS EJES PRINCIPALES."),
    ("ORIENTATIONS ARE MEASURED CLOCKWISE FROM PLANT NORTH (0°), LOOKING DOWN.",
     "ORIENTACIONES EN SENTIDO HORARIO DESDE EL NORTE DE PLANTA (0°), VISTO DESDE ARRIBA."),
    ("TRAYS, DISTRIBUTORS AND CHIMNEY TRAY BY TRAY VENDOR. SUPPORT RINGS BY VESSEL FABRICATOR.",
     "BANDEJAS, DISTRIBUIDORES Y BANDEJA DE CHIMENEA POR EL SUMINISTRADOR. ANILLOS SOPORTE POR EL FABRICANTE."),
    ("OPEN NOZZLES TO BE CLOSED WITH COVERS FOR TRANSPORT.",
     "LAS CONEXIONES ABIERTAS IRÁN PROTEGIDAS CON TAPAS PARA EL TRANSPORTE."),
    ("PLATFORMS AND LADDERS BY OTHERS; CLIPS BY VESSEL FABRICATOR.",
     "PLATAFORMAS Y ESCALERAS POR OTROS; CLIPS POR EL FABRICANTE."),
    ("STEAM-OUT CONDITIONS: 3.5 barg @ 150°C.", "CONDICIONES DE VAPORIZADO: 3,5 barg @ 150°C."),
    ("FOR HYDROTEST IN HORIZONTAL POSITION, ADD STATIC HEAD TO TEST PRESSURE.",
     "PARA LA PRUEBA EN HORIZONTAL, SUMAR LA COLUMNA ESTÁTICA A LA PRESIÓN DE PRUEBA."),
]


def _bandejas() -> list[Bandeja]:
    zs: list[tuple[int, float]] = []
    z = 25900.0
    for n in range(1, 21):  # sección superior Ø2200
        zs.append((n, z))
        z -= 1000.0 if n in (6, 13) else 610.0  # huecos ampliados para M5 y M4
    z = 9800.0
    for n in range(21, 28):  # sección inferior Ø3000
        zs.append((n, z))
        z -= {24: 1100.0, 25: 600.0, 26: 600.0}.get(n, 650.0)  # hueco para M3
    out = [Bandeja(n, round(zz, 1)) for n, zz in zs]
    out.append(Bandeja(28, 4500.0, "CHIMNEY"))
    return out


def construir() -> Equipo:
    tramos = [
        Tramo(4200, 3000, 22, "SA-516 Gr.70N", chapado=3.0, material_chapado="SA-240 316L"),
        Tramo(6000, 3000, 20, "SA-516 Gr.70N"),
        Tramo(1500, 3000, 22, "SA-516 Gr.70N", tipo="cone", di_sup=2200),
        Tramo(7800, 2200, 16, "SA-516 Gr.70N"),
        Tramo(7800, 2200, 14, "SA-516 Gr.70N"),
    ]
    WN, LWN = "WN", "LWN"
    B = Boquilla
    boquillas = [
        B("N1", 10, 150, "RICH AMINE FEED", z=23765, orient=90, proyeccion=1500, refuerzo=(560, 16),
          observaciones="W/ INLET DISTRIBUTOR", descripcion_es="ALIMENTACIÓN AMINA RICA", sch="40"),
        B("N2", 6, 150, "REFLUX INLET", z=26350, orient=0, proyeccion=1500, observaciones="W/ INTERNAL PIPE",
          descripcion_es="ENTRADA DE REFLUJO", sch="40"),
        B("N3", 20, 150, "OVERHEAD VAPOR OUTLET", ubicacion="top_head", radial=0, orient=0, proyeccion=1150,
          direccion="axial", refuerzo=(900, 14), descripcion_es="SALIDA DE VAPOR DE CABEZA", sch="STD"),
        B("N4", 10, 150, "LEAN AMINE OUTLET", ubicacion="bottom_head", radial=0, z=-1450, orient=135, proyeccion=2000,
          direccion="codo", descripcion_es="SALIDA DE AMINA POBRE", sch="80",
          observaciones="INT. ELBOW THROUGH SKIRT (PO1)"),
        B("N5", 24, 150, "REBOILER VAPOR RETURN", z=3700, orient=270, proyeccion=2000, refuerzo=(1250, 22),
          observaciones="W/ IMPINGEMENT BAFFLE", descripcion_es="RETORNO DEL REHERVIDOR", sch="STD"),
        B("N6", 18, 150, "REBOILER DRAW-OFF", z=4850, orient=180, proyeccion=2000, refuerzo=(940, 22),
          descripcion_es="SALIDA AL REHERVIDOR", sch="STD"),
        B("N7", 4, 150, "SEMI-LEAN SIDE DRAW", z=7000, orient=315, proyeccion=1900,
          descripcion_es="EXTRACCIÓN LATERAL", sch="80"),
        B("N8", 3, 150, "SPARE", z=15665, orient=45, proyeccion=1500, ciega=True,
          observaciones="W/ BLIND FLANGE", descripcion_es="RESERVA", sch="80"),
        B("N9", 8, 150, "SEMI-LEAN AMINE INLET", z=12400, orient=270, proyeccion=1500, refuerzo=(450, 16),
          observaciones="W/ DISTRIBUTOR", descripcion_es="ENTRADA AMINA SEMIPOBRE", sch="40"),
        B("W1", 3, 150, "WASH WATER INLET", z=25595, orient=60, proyeccion=1500, descripcion_es="AGUA DE LAVADO",
          sch="80"),
        B("M1", 24, 150, "MANHOLE", z=2000, orient=0, proyeccion=2000, pescante=True, ciega=True,
          observaciones="W/ BLIND FLANGE & DAVIT", descripcion_es="BOCA DE HOMBRE", sch="STD", refuerzo=(1250, 22)),
        B("M2", 24, 150, "MANHOLE", z=5025, orient=225, proyeccion=2000, pescante=True, ciega=True,
          observaciones="W/ BLIND FLANGE & DAVIT", descripcion_es="BOCA DE HOMBRE", sch="STD", refuerzo=(1250, 22)),
        B("M3", 24, 150, "MANHOLE", z=7300, orient=45, proyeccion=2000, pescante=True, ciega=True,
          observaciones="W/ BLIND FLANGE & DAVIT", descripcion_es="BOCA DE HOMBRE", sch="STD", refuerzo=(1250, 22)),
        B("M4", 24, 150, "MANHOLE", z=17690, orient=135, proyeccion=1500, pescante=True, ciega=True,
          observaciones="W/ BLIND FLANGE & DAVIT", descripcion_es="BOCA DE HOMBRE", sch="STD", refuerzo=(1250, 16)),
        B("M5", 24, 150, "MANHOLE", z=22350, orient=315, proyeccion=1500, pescante=True, ciega=True,
          observaciones="W/ BLIND FLANGE & DAVIT", descripcion_es="BOCA DE HOMBRE", sch="STD", refuerzo=(1250, 14)),
        B("V1", 2, 150, "VENT", ubicacion="top_head", radial=650, orient=270, proyeccion=950, direccion="axial",
          ciega=True, observaciones="W/ BLIND FLANGE", descripcion_es="VENTEO", sch="160", tipo=LWN),
        B("S1", 6, 150, "SAFETY VALVE", ubicacion="top_head", radial=650, orient=90, proyeccion=1050,
          direccion="axial", descripcion_es="VÁLVULA DE SEGURIDAD", sch="40", refuerzo=(330, 14)),
        B("D1", 2, 150, "DRAIN", ubicacion="bottom_head", radial=800, orient=45, proyeccion=1150, direccion="axial",
          descripcion_es="DRENAJE", sch="160", tipo=LWN),
        B("U1", 2, 150, "STEAM-OUT", z=600, orient=150, proyeccion=1900, descripcion_es="VAPORIZADO", sch="160",
          tipo=LWN),
        B("P1", 1.5, 300, "PRESSURE INSTRUMENT", z=26900, orient=120, proyeccion=1500, tipo=LWN, sch="160",
          descripcion_es="INSTRUMENTO DE PRESIÓN"),
        B("P2", 1.5, 300, "PRESSURE INSTRUMENT", z=10950, orient=150, proyeccion=1900, tipo=LWN, sch="160",
          descripcion_es="INSTRUMENTO DE PRESIÓN", observaciones="ON CONE"),
        B("P3", 1.5, 300, "PRESSURE INSTRUMENT", z=4150, orient=120, proyeccion=1900, tipo=LWN, sch="160",
          descripcion_es="INSTRUMENTO DE PRESIÓN"),
        B("T1", 1.5, 300, "TEMPERATURE INSTRUMENT", z=26600, orient=200, proyeccion=1500, tipo=LWN, sch="160",
          descripcion_es="INSTRUMENTO DE TEMPERATURA"),
        B("T2", 1.5, 300, "TEMPERATURE INSTRUMENT", z=13835, orient=200, proyeccion=1500, tipo=LWN, sch="160",
          descripcion_es="INSTRUMENTO DE TEMPERATURA"),
        B("T3", 1.5, 300, "TEMPERATURE INSTRUMENT", z=9475, orient=200, proyeccion=1900, tipo=LWN, sch="160",
          descripcion_es="INSTRUMENTO DE TEMPERATURA"),
        B("T4", 1.5, 300, "TEMPERATURE INSTRUMENT", z=3000, orient=200, proyeccion=1900, tipo=LWN, sch="160",
          descripcion_es="INSTRUMENTO DE TEMPERATURA"),
        B("A1", 2, 150, "NITROGEN PURGE", z=26900, orient=30, proyeccion=1500, tipo=LWN, sch="160",
          descripcion_es="PURGA DE NITRÓGENO"),
    ]
    for marca, z, orient, grupo in (("L1", 3450, 300, "L1-3-5"), ("L3", 3450, 325, "L1-3-5"),
                                    ("L5", 3450, 350, "L1-3-5"), ("L2", 450, 300, "L2-4-6"),
                                    ("L4", 450, 325, "L2-4-6"), ("L6", 450, 350, "L2-4-6")):
        boquillas.append(B(marca, 2, 300, "LEVEL INSTRUMENT", z=z, orient=orient, proyeccion=1900, tipo=LWN,
                           sch="160", grupo=grupo, descripcion_es="INSTRUMENTO DE NIVEL"))
    faldon = Faldon(
        altura=3500, espesor=16, material="SA-516 Gr.70", od=3050, anillo_od=3450, anillo_id=2750,
        anillo_espesor=45, bcd=3300, n_pernos=24, perno="M42", desfase_pernos=7.5, ignifugado=50,
        aberturas=[Abertura("access", 45, 1100, 600, "AO1"), Abertura("access", 225, 1100, 600, "AO2"),
                   Abertura("pipe", 135, 3500 - 1450, 420, "PO1")]
        + [Abertura("vent", o, 3500 - 250, 76, f"SV{i + 1}") for i, o in enumerate((0, 90, 180, 270))],
    )
    accesorios = [
        Accesorio("trunnion", 25000, 90, {"od": 323.9, "largo": 350, "masa": 310}),
        Accesorio("trunnion", 25000, 270, {"od": 323.9, "largo": 350, "masa": 310}),
        Accesorio("tailing_lug", -3500, 180, {"espesor": 50, "masa": 260}),
        Accesorio("grounding_lug", -3100, 90, {"masa": 2}),
        Accesorio("grounding_lug", -3100, 270, {"masa": 2}),
        Accesorio("nameplate", -1800, 0, {"masa": 6}),
    ] + [Accesorio("insulation_ring", z, 0, {"masa": 35}) for z in (3000, 6000, 9000, 13000, 16000, 19000,
                                                                   22000, 25000)]
    diseno = Diseno(
        p_int=6.5, p_ext="FV", t_diseno=160, mdmt=-10, p_op=1.4, t_op=126, corrosion=3.0, eficiencia=1.0,
        radiografia="FULL", pwht=True, fluido="AMINE (MDEA 45 %) + H2S + CO2", densidad=1030,
        servicio="WET H2S / AMINE", aislamiento="75 mm HEAT CONSERVATION", aislamiento_mm=75,
        ignifugado="SKIRT 50 mm IN / 50 mm OUT", nivel_operacion=2600, categoria_ped="IV / G",
    )
    plataformas = [Plataforma(5800, 300, 60, 1100), Plataforma(17200, 90, 180, 1000), Plataforma(26950, 0, 360, 1000)]
    return Equipo(
        tag="SYN-C-1101", denominacion="AMINE REGENERATOR", denominacion_es="REGENERADOR DE AMINA",
        tipo=EquipmentType.COLUMN, tramos=tramos,
        fondo_sup=Fondo(HeadType.ELLIPSOIDAL_2_1, 14, "SA-516 Gr.70N", espesor_nominal=18),
        fondo_inf=Fondo(HeadType.ELLIPSOIDAL_2_1, 22, "SA-516 Gr.70N", espesor_nominal=26),
        boquillas=boquillas, diseno=diseno, numero_plano="SYN-1101-GA-001", rev="1", fecha="2026-10-02",
        descripcion_rev="ISSUED FOR DESIGN", unidad="U-11 AMINE REGENERATION", faldon=faldon, bandejas=_bandejas(),
        plataformas=plataformas, accesorios=accesorios, convenciones=Convenciones(),
        revisiones=[("1", "2026-10-02", "ISSUED FOR DESIGN / EMITIDO PARA DISEÑO", "J.R.", "M.S.", "A.L.")],
        notas=_NOTAS, peso_internos=1800.0,
    )


def revision_2(e: Equipo) -> Equipo:
    """Rev 2 con cambios de ingeniería reales (los que un delta tiene que encontrar)."""
    r = e.copia(rev="2", fecha="2026-11-16", descripcion_rev="NOZZLES REVISED PER PROCESS COMMENTS")
    r.revisiones = e.revisiones + [("2", "2026-11-16", "N1, N7, M3 REVISED; A2 ADDED; DESIGN TEMP. 175°C",
                                    "J.R.", "M.S.", "A.L.")]
    n1 = r.boquilla("N1")
    n1.nps, n1.refuerzo = 12, (660, 16)  # 10" → 12"
    n7 = r.boquilla("N7")
    n7.orient = 330  # 315° → 330°
    m3 = r.boquilla("M3")
    m3.z = 7350  # sube 50 mm
    r.boquillas.append(Boquilla("A2", 2, 150, "ANTIFOAM INJECTION", z=24375, orient=150, proyeccion=1500,
                                tipo="LWN", sch="160", descripcion_es="INYECCIÓN DE ANTIESPUMANTE"))
    r.diseno.t_diseno = 175  # cambia MAWP y prueba hidráulica, que se recalculan
    r.tramos[4].espesor = 16  # el tramo superior pasa de 14 a 16
    r.nubes = ["N1", "N7", "M3", "A2", "t_diseno", "tramo5"]
    return r

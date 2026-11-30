"""Modelo paramétrico de un equipo a presión: es la única fuente de la que salen el plano y su verdad.

Unidades: mm, kg, bar g, °C y grados. Eje del equipo: z desde la línea de tangencia inferior (BTL) hacia arriba;
en horizontales, z desde la tangencia de referencia (izquierda). Orientación en planta: 0° = norte de planta y
ángulos en sentido horario vistos desde arriba, salvo que el equipo diga otra cosa en ``convenciones``.

Todo lo derivado (TL-TL, cotas de cada tramo, volúmenes, pesos, centro de gravedad, espesor requerido, clase mínima
de brida, presión de prueba) se calcula aquí con ``vellum.core.normas``, para que el plano limpio sea coherente de
verdad y cada trampa rompa una sola cosa.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from vellum.core.contrato.esquema import EquipmentType, HeadType
from vellum.core.normas import bridas, fondos, materiales, tuberia

AGUA = 1000.0  # kg/m³


# --------------------------------------------------------------------------- piezas
@dataclass
class Tramo:
    """Tramo de envolvente, de abajo arriba. Un cono va de ``di`` (abajo) a ``di_sup`` (arriba)."""

    largo: float
    di: float
    espesor: float
    material: str = "SA-516 Gr.70N"
    tipo: str = "cyl"  # cyl | cone
    di_sup: float | None = None
    chapado: float = 0.0  # espesor del chapado interior (mm)
    material_chapado: str | None = None

    @property
    def di_arriba(self) -> float:
        return self.di_sup if self.tipo == "cone" and self.di_sup else self.di


@dataclass
class Fondo:
    tipo: HeadType
    espesor: float  # mínimo tras conformado (lo que pone el plano)
    material: str = "SA-516 Gr.70N"
    espesor_nominal: float | None = None
    pestana: float = 50.0  # tramo recto (straight flange)


@dataclass
class Abertura:
    """Hueco en el faldón: acceso, paso de tubería o venteo."""

    tipo: str  # access | pipe | vent
    orient: float
    z: float  # cota del centro sobre la base del anillo
    diametro: float
    marca: str = ""


@dataclass
class Faldon:
    altura: float  # base del anillo -> BTL
    espesor: float
    material: str = "SA-516 Gr.70"
    od: float | None = None  # por defecto, el OD del tramo inferior
    anillo_od: float = 0.0
    anillo_id: float = 0.0
    anillo_espesor: float = 40.0
    bcd: float = 0.0
    n_pernos: int = 24
    perno: str = "M42"
    desfase_pernos: float = 0.0  # orientación del primer perno
    aberturas: list[Abertura] = field(default_factory=list)
    ignifugado: float = 0.0  # mm, dentro y fuera
    material_anillo: str = "S-275JR"


@dataclass
class Patas:
    n: int
    altura: float  # base -> BTL
    perfil: str  # pipe | angle | H
    tamano: float  # diámetro del tubo o canto del perfil
    circulo: float | None = None
    orient_inicio: float = 45.0
    designacion: str = ""


@dataclass
class Sillas:
    posiciones: list[float]  # desde la TL de referencia
    alto_eje: float
    ancho: float
    base: float
    angulo_contacto: float = 120.0
    fija: int = 0  # índice de la silla fija


@dataclass
class Boquilla:
    marca: str
    nps: float
    clase: int
    servicio: str
    ubicacion: str = "shell"  # shell | top_head | bottom_head
    z: float | None = None  # cota del eje desde la BTL (virola)
    orient: float = 0.0
    proyeccion: float = 0.0  # virola: eje -> cara de brida; fondo: TL -> cara de brida
    radial: float = 0.0  # fondos: distancia al eje
    tipo: str = "WN"  # WN | LWN | SO | BLIND
    cara: str = "RF"  # RF | RTJ | FF
    norma: str = "B16.5"
    sch: str = "80"
    direccion: str = "radial"  # radial | axial | down | up | tangencial
    desvio: float = 0.0  # boquillas tangenciales: desplazamiento del eje respecto al radio (mm)
    refuerzo: tuple[float, float] | None = None  # (OD, espesor) de la placa de refuerzo
    proy_interior: float = 0.0
    observaciones: str = ""
    descripcion_es: str = ""
    grupo: str | None = None  # agrupación en la tabla: «L1-3-5», «M3, M5-6»
    orient_rotulo: float | None = None  # trampas: ángulo escrito distinto del dibujado
    cantidad: int = 1
    pescante: bool = False
    ciega: bool = False
    detalle: str | None = None  # letra del detalle donde se dibuja

    @property
    def od_tubo(self) -> float:
        return tuberia.pipe_od(self.nps)

    def brida(self) -> bridas.FlangeDims:
        serie = "A" if self.nps > 24 and "47" in self.norma else None
        return bridas.flange(self.nps, self.clase, series=serie)


@dataclass
class Bandeja:
    numero: int
    z: float
    tipo: str = "VALVE"  # VALVE | CHIMNEY | PACKING


@dataclass
class Plataforma:
    z: float
    desde: float
    hasta: float
    ancho: float = 1000.0


@dataclass
class Accesorio:
    tipo: str  # trunnion | lifting_lug | tailing_lug | grounding_lug | nameplate | insulation_ring | platform_clip
    z: float
    orient: float = 0.0
    datos: dict = field(default_factory=dict)


@dataclass
class Diseno:
    codigo: str = "ASME VIII DIV 1 ED.2023"
    p_int: float = 0.0  # bar g
    p_ext: str = "FV"  # «FV» (vacío total) o valor
    t_diseno: float = 0.0
    mdmt: float = -10.0
    p_op: float = 0.0
    t_op: float = 0.0
    corrosion: float = 3.0
    eficiencia: float = 1.0
    radiografia: str = "FULL"
    pwht: bool = True
    fluido: str = ""
    densidad: float = 1000.0
    servicio: str = ""
    aislamiento: str = "NO"
    aislamiento_mm: float = 0.0
    ignifugado: str = "NO"
    pintura: str = "SYSTEM 1"
    sismo: str = "EUROCODE-8 / NCSR-02"
    viento: str = "ASCE-7-22"
    nivel_operacion: float = 0.0  # cota del líquido de operación desde la BTL
    categoria_ped: str = "IV / G"
    densidad_prueba: float = AGUA


@dataclass
class Convenciones:
    datum: str = "btl"  # btl | base
    referencia_cotas: str = "TO T.L."  # cómo se escribe: «TO T.L.», «EL.+»
    proyeccion: str = "axis"  # axis | shell_od
    cero: float = 0.0
    horario: bool = True


@dataclass
class Equipo:
    tag: str
    denominacion: str
    denominacion_es: str
    tipo: EquipmentType
    tramos: list[Tramo]
    fondo_sup: Fondo
    fondo_inf: Fondo
    boquillas: list[Boquilla]
    diseno: Diseno
    numero_plano: str
    rev: str
    fecha: str
    descripcion_rev: str
    proyecto: str = "OPEN BENCHMARK"
    cliente: str = "VELLUM"
    unidad: str = ""
    faldon: Faldon | None = None
    patas: Patas | None = None
    sillas: Sillas | None = None
    bandejas: list[Bandeja] = field(default_factory=list)
    plataformas: list[Plataforma] = field(default_factory=list)
    accesorios: list[Accesorio] = field(default_factory=list)
    convenciones: Convenciones = field(default_factory=Convenciones)
    revisiones: list[tuple[str, str, str, str, str, str]] = field(default_factory=list)
    notas: list[tuple[str, str]] = field(default_factory=list)  # (inglés, español)
    material_boquillas: str = "SA-105N"
    material_tubo: str = "SA-106 Gr.B"
    material_internos: str = "SS410S"
    peso_internos: float = 0.0  # kg extra (bandejas, distribuidores)
    nubes: list[str] = field(default_factory=list)  # claves de lo que cambia respecto a la revisión anterior
    # trampas: valores que el plano escribe aunque no cuadren con el modelo (los faults que se esperan)
    pesos_forzados: dict[str, float] | None = None
    p_prueba_forzada: float | None = None
    trampa: str | None = None

    # ----------------------------------------------------------------- geometría
    @property
    def tl_tl(self) -> float:
        return sum(t.largo for t in self.tramos)

    def z_tramos(self) -> list[tuple[float, float, Tramo]]:
        out, z = [], 0.0
        for t in self.tramos:
            out.append((z, z + t.largo, t))
            z += t.largo
        return out

    def di_en(self, z: float) -> float:
        """Diámetro interior a la cota ``z`` (interpola en conos)."""
        for z0, z1, t in self.z_tramos():
            if z0 - 1e-6 <= z <= z1 + 1e-6:
                if t.tipo == "cone":
                    f = (z - z0) / t.largo
                    return t.di + (t.di_arriba - t.di) * f
                return t.di
        return self.tramos[-1].di_arriba if z > self.tl_tl else self.tramos[0].di

    def esp_en(self, z: float) -> float:
        for z0, z1, t in self.z_tramos():
            if z0 - 1e-6 <= z <= z1 + 1e-6:
                return t.espesor + t.chapado
        return self.tramos[-1].espesor

    def ro_en(self, z: float) -> float:
        return self.di_en(z) / 2 + self.esp_en(z)

    @property
    def di_inf(self) -> float:
        return self.tramos[0].di

    @property
    def di_sup(self) -> float:
        return self.tramos[-1].di_arriba

    def perfil_fondo(self, arriba: bool, exterior: bool = True) -> fondos.HeadProfile:
        f = self.fondo_sup if arriba else self.fondo_inf
        di = self.di_sup if arriba else self.di_inf
        if exterior:
            return fondos.outer_profile(f.tipo, di, f.espesor)
        return fondos.head_profile(f.tipo, di)

    def prof_fondo(self, arriba: bool, exterior: bool = True) -> float:
        return self.perfil_fondo(arriba, exterior).depth

    # ----------------------------------------------------------------- boquillas
    def z_cara(self, b: Boquilla) -> float:
        """Cota de la cara de brida de una boquilla de fondo (desde la BTL)."""
        if b.ubicacion == "top_head":
            return self.tl_tl + b.proyeccion
        if b.ubicacion == "bottom_head":
            return -b.proyeccion
        raise ValueError(b.marca)

    def boquilla(self, marca: str) -> Boquilla:
        for b in self.boquillas:
            if b.marca == marca:
                return b
        raise KeyError(marca)

    # ----------------------------------------------------------------- cálculos
    def espesor_requerido(self, tramo: Tramo) -> float:
        """UG-27(c)(1): t = P·R/(S·E − 0,6·P) + CA, con R interior corroído."""
        S = materiales.allowable_stress(tramo.material, self.diseno.t_diseno) or 138.0
        P = self.diseno.p_int / 10.0  # bar -> MPa
        R = max(tramo.di, tramo.di_arriba) / 2 + self.diseno.corrosion
        t = P * R / (S * self.diseno.eficiencia - 0.6 * P)
        if tramo.tipo == "cone":
            alfa = math.atan(abs(tramo.di - tramo.di_arriba) / 2 / tramo.largo)
            t = P * max(tramo.di, tramo.di_arriba) / (2 * math.cos(alfa) * (S * self.diseno.eficiencia - 0.6 * P))
        return t + self.diseno.corrosion

    def mawp(self) -> float:
        """MAWP (bar g) en caliente y corroído: la menor de los tramos (UG-27 invertida)."""
        vals = []
        for t in self.tramos:
            S = materiales.allowable_stress(t.material, self.diseno.t_diseno) or 138.0
            tc = t.espesor - self.diseno.corrosion
            R = max(t.di, t.di_arriba) / 2 + self.diseno.corrosion
            vals.append(S * self.diseno.eficiencia * tc / (R + 0.6 * tc) * 10.0)
        return round(min(vals), 1)

    def p_prueba(self) -> float:
        """UG-99(b): 1,3 · MAWP · S_frío / S_caliente, en la cota más alta."""
        if self.p_prueba_forzada is not None:
            return self.p_prueba_forzada
        m = self.tramos[0].material
        s_frio = materiales.allowable_stress(m, 40) or 138.0
        s_cal = materiales.allowable_stress(m, self.diseno.t_diseno) or 138.0
        return round(1.3 * self.mawp() * s_frio / s_cal, 1)

    def clase_minima(self) -> int:
        return bridas.min_class_for(self.diseno.p_int, self.diseno.t_diseno, self.material_boquillas) or 150

    # ----------------------------------------------------------------- volúmenes y pesos
    def volumen_interior(self) -> float:
        """m³ entre fondos (envolvente + los dos fondos)."""
        v = 0.0
        for _, _, t in self.z_tramos():
            r0, r1 = t.di / 2, t.di_arriba / 2
            v += math.pi * t.largo / 3 * (r0 * r0 + r0 * r1 + r1 * r1)
        v += self.perfil_fondo(True, False).volume() + self.perfil_fondo(False, False).volume()
        return v / 1e9

    def _vol_hasta(self, z_nivel: float) -> float:
        """m³ de líquido desde el fondo inferior hasta ``z_nivel`` (aprox. por tramos)."""
        v = self.perfil_fondo(False, False).volume() / 1e9
        for z0, z1, t in self.z_tramos():
            if z_nivel <= z0:
                break
            h = min(z_nivel, z1) - z0
            r = (t.di + t.di_arriba) / 4
            v += math.pi * r * r * h / 1e9
        return v

    def masas(self) -> dict[str, tuple[float, float]]:
        """(masa kg, cota del centro de gravedad desde la BTL) por grupo de piezas."""
        out: dict[str, tuple[float, float]] = {}
        acero = lambda mat: materiales.steel_density(mat) / 1e9  # kg/mm³
        m_env, mz_env = 0.0, 0.0
        for z0, z1, t in self.z_tramos():
            r0, r1 = t.di / 2, t.di_arriba / 2
            e = t.espesor + t.chapado
            vol = math.pi * t.largo / 3 * ((r0 + e) ** 2 + (r0 + e) * (r1 + e) + (r1 + e) ** 2) - \
                math.pi * t.largo / 3 * (r0 * r0 + r0 * r1 + r1 * r1)
            m = vol * acero(t.material)
            m_env += m
            mz_env += m * (z0 + z1) / 2
        out["shell"] = (m_env, mz_env / m_env)
        for arriba, clave in ((True, "top_head"), (False, "bottom_head")):
            f = self.fondo_sup if arriba else self.fondo_inf
            vo = self.perfil_fondo(arriba, True).volume()
            vi = self.perfil_fondo(arriba, False).volume()
            m = (vo - vi) * acero(f.material)
            d = self.prof_fondo(arriba, True) * 0.4
            out[clave] = (m, self.tl_tl + d if arriba else -d)
        if self.faldon:
            fa = self.faldon
            od = fa.od or (self.di_inf + 2 * self.tramos[0].espesor)
            m = math.pi * ((od / 2) ** 2 - (od / 2 - fa.espesor) ** 2) * fa.altura * acero(fa.material)
            ma = math.pi * ((fa.anillo_od / 2) ** 2 - (fa.anillo_id / 2) ** 2) * fa.anillo_espesor * acero(fa.material)
            out["skirt"] = (m + ma, -fa.altura * 0.55)
            if fa.ignifugado:
                vol_ig = 2 * math.pi * od * fa.ignifugado * fa.altura
                out["fireproofing"] = (vol_ig * 2400 / 1e9, -fa.altura / 2)
        if self.patas:
            p = self.patas
            m = p.n * p.altura * 12.0 * p.tamano / 100.0 / 1000 * 10  # perfil aprox. kg/m ∝ canto
            out["legs"] = (m, -p.altura / 2)
        if self.sillas:
            s = self.sillas
            m = len(s.posiciones) * (s.base * s.alto_eje * 0.6 * 12 + s.ancho * s.base * 20) * acero("SA-516-70")
            out["saddles"] = (m, -s.alto_eje * 0.6)
        m_bq, mz_bq = 0.0, 0.0
        for b in self.boquillas:
            fl = b.brida()
            m_brida = math.pi / 4 * (fl.od ** 2 - (b.od_tubo - 2 * tuberia.wall_thickness(b.nps, None)) ** 2) * \
                fl.thickness * acero("SA-105")
            largo_cuello = max(b.proyeccion - (self.ro_en(b.z) if b.ubicacion == "shell" and b.z is not None else 0),
                               fl.hub_length)
            m_cuello = math.pi * b.od_tubo * tuberia.wall_thickness(b.nps, None) * largo_cuello * acero("SA-106-B")
            m = (m_brida * (2 if b.ciega else 1) + m_cuello) * b.cantidad
            zb = b.z if b.ubicacion == "shell" and b.z is not None else self.z_cara(b)
            m_bq += m
            mz_bq += m * zb
        if m_bq:
            out["nozzles"] = (m_bq, mz_bq / m_bq)
        if self.bandejas:
            m = 0.0
            mz = 0.0
            for bd in self.bandejas:
                d = self.di_en(bd.z)
                mb = math.pi / 4 * (d / 1000) ** 2 * (55.0 if bd.tipo != "CHIMNEY" else 80.0)
                m += mb
                mz += mb * bd.z
            out["internals"] = (m + self.peso_internos, mz / m if m else self.tl_tl / 2)
        elif self.peso_internos:
            out["internals"] = (self.peso_internos, self.tl_tl / 2)
        m_acc, mz_acc = 0.0, 0.0
        for a in self.accesorios:
            m = float(a.datos.get("masa", 0.0))
            m_acc += m
            mz_acc += m * a.z
        if m_acc:
            out["attachments"] = (m_acc, mz_acc / m_acc)
        return out

    def pesos(self) -> dict[str, float]:
        """Pesos redondeados a kg, como los da un GA."""
        if self.pesos_forzados:
            return dict(self.pesos_forzados)
        ms = self.masas()
        fab = sum(m for k, (m, _) in ms.items() if k not in ("internals", "fireproofing"))
        vacio = fab + sum(ms[k][0] for k in ("internals",) if k in ms)
        izado = vacio + ms.get("fireproofing", (0.0, 0.0))[0]
        liquido = self._vol_hasta(self.diseno.nivel_operacion) * self.diseno.densidad if self.diseno.nivel_operacion else 0
        operacion = izado + liquido
        prueba = vacio + self.volumen_interior() * self.diseno.densidad_prueba
        return {"fabrication": round(fab), "transport": round(fab * 1.04), "lifting": round(izado),
                "empty": round(vacio), "operating": round(operacion), "test": round(prueba)}

    def cdg(self, operacion: bool = False) -> float:
        ms = self.masas()
        m = sum(v[0] for v in ms.values())
        mz = sum(v[0] * v[1] for v in ms.values())
        if operacion and self.diseno.nivel_operacion:
            ml = self._vol_hasta(self.diseno.nivel_operacion) * self.diseno.densidad
            m += ml
            mz += ml * self.diseno.nivel_operacion / 2
        return round(mz / m)

    def copia(self, **cambios) -> "Equipo":
        """Copia profunda con cambios de primer nivel (para revisiones y trampas)."""
        import copy

        e = copy.deepcopy(self)
        for k, v in cambios.items():
            setattr(e, k, v)
        return e


def fraccion_nps(nps: float) -> str:
    """12 → 12", 1.5 → 1 1/2", 0.75 → 3/4"."""
    ent = int(nps)
    resto = round(nps - ent, 3)
    frac = {0.25: "1/4", 0.5: "1/2", 0.75: "3/4"}.get(resto)
    if frac:
        return f'{ent} {frac}"' if ent else f'{frac}"'
    return f'{ent}"'


__all__ = ["Tramo", "Fondo", "Abertura", "Faldon", "Patas", "Sillas", "Boquilla", "Bandeja", "Plataforma",
           "Accesorio", "Diseno", "Convenciones", "Equipo", "fraccion_nps", "replace"]

"""Diccionario cerrado de conceptos: de las palabras del ingeniero a (entity_type, field_name).

Por qué un diccionario y no vectores: medido con databricks-qwen3-embedding-0-6b (26 nov), los conceptos vecinos
están a 0,80-0,91 de similitud (cuello/brida 0,91, carcasa/fondo 0,90, diseño/mínima 0,91) y las preguntas
aciertan con márgenes de 0,01-0,12. Un vector no puede decidir entre ellos; unas palabras discriminantes, sí.

Cada concepto tiene:
* `nucleo`   — términos que lo nombran (presión, espesor…). Sin núcleo no es candidato.
* `disc`     — grupos de discriminantes (diseño | operación | prueba…). Puntúa un grupo por cada uno presente.
* `excluye`  — términos que lo descartan (la temperatura de diseño se descarta si dice «mínima»).

Reglas (resolver_concepto):
1. Candidatos = núcleo presente, sin exclusión, del tipo de entidad que nombra la pregunta (si nombra alguno).
2. Gana la puntuación más alta. Si nadie puntúa, el principal son los que no tienen discriminantes (el único del
   grupo) y, si no hay, el grupo entero: «presión» devuelve diseño, operación, prueba y MAWP; no elige.
3. Si los ganadores son de varios tipos de entidad y la pregunta no nombra ninguno → AMBIGUO (hay que preguntar).

Cubre los dos vocabularios: el del JSON definitivo (silver.extracted_fields: s, theta, dn…) y el de las lecturas
del extractor (silver.extractions.readings: elevation, orientation, size…).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .texto import alguno, tokens

# ------------------------------------------------------------------ términos comunes

PRES = ("presion", "presiones", "pressure", "pressures")
TEMP = ("temperatura*", "temperature*", "temp")
DIS = ("diseno", "design")
OPE = ("operacion", "operativa", "operating", "operation", "trabajo", "servicio", "service", "working", "normal")
TEST = ("prueb*", "probar", "test*", "hidrostat*", "hydrostat*", "hydrotest")
PESO = ("peso", "pesos", "pesa", "pesan", "masa", "weight*")
ESP = ("espesor*", "grosor*", "thk", "thickness", "thick", "grueso", "gruesa")
DIAM = ("diametro*", "diameter*")
INT = ("interior*", "interno*", "inner", "inside", "int")
EXT = ("exterior*", "externo*", "outer", "outside", "od", "ext")
LONG = ("longitud*", "largo", "larga", "length")
ALT = ("altura*", "alto", "elevacion*", "elevation", "height", "cota", "cotas")
POS = ("posicion*", "ubicacion*", "donde", "situacion", "situada", "situado", "colocada", "colocado")
ANG = ("angulo*", "angle*", "orientacion*", "orientation", "azimut*", "grados")
TIPO = ("tipo", "tipos", "type", "kind", "forma")
SIZE = ("tamano*", "size", "medida", "calibre", "dn", "nps", "nominal", "pulgada*")
RATING = ("rating", "clase", "class", "libras", "lb", "lbs", "#", "pn", "clase de presion")
BRIDA = ("brida*", "flange*")
CUELLO = ("cuello*", "neck", "tubo", "pipe")
ANILLO = ("anillo*", "ring")
ABAJO = ("base", "inferior", "abajo", "bottom")
ARRIBA = ("superior", "arriba", "top")


@dataclass(frozen=True)
class Concepto:
    entidad: str                                   # entity_type de fields
    campo: str                                     # field_name de fields
    etiqueta: str                                  # nombre para el ingeniero (y texto del vector)
    nucleo: tuple[str, ...]
    disc: tuple[tuple[str, ...], ...] = ()
    excluye: tuple[str, ...] = ()
    deriva: tuple[str, str, str] | None = None     # ("resta", id_a, id_b): a - b si el campo no existe
    vocabulario: str = "json"                      # json (extracted_fields) · lecturas (readings del extractor)

    @property
    def id(self) -> str:
        return f"{self.entidad}.{self.campo}"


def _c(entidad, campo, etiqueta, nucleo, disc=(), excluye=(), deriva=None, vocabulario="json") -> Concepto:
    return Concepto(entidad, campo, etiqueta, tuple(nucleo), tuple(tuple(g) for g in disc), tuple(excluye), deriva,
                    vocabulario)


CONCEPTOS: list[Concepto] = [
    # ---------------------------------------------------------- datos de diseño
    _c("DESIGN_DATA", "code", "código de diseño del recipiente", ("codigo*", "code", "norma*", "asme", "standard"),
       disc=[DIS + ("construccion", "recipiente", "vessel")]),
    _c("DESIGN_DATA", "corrosion_allowance", "sobreespesor de corrosión", ("corros*", "sobreespesor*", "c a")),
    _c("DESIGN_DATA", "design_pressure", "presión de diseño", PRES, disc=[DIS]),
    _c("DESIGN_DATA", "operating_pressure", "presión de operación", PRES, disc=[OPE]),
    _c("DESIGN_DATA", "test_pressure", "presión de prueba hidrostática", PRES, disc=[TEST]),
    _c("DESIGN_DATA", "mawp", "presión máxima admisible de trabajo (MAWP)", PRES + ("mawp",),
       disc=[("mawp", "maxim*", "max"), ("mawp", "admisible*", "allowable")]),
    _c("DESIGN_DATA", "design_temperature", "temperatura de diseño", TEMP, disc=[DIS], excluye=("minim*", "min", "mdmt")),
    _c("DESIGN_DATA", "operating_temperature", "temperatura de operación", TEMP, disc=[OPE]),
    _c("DESIGN_DATA", "min_design_temperature", "temperatura mínima de diseño (MDMT)", TEMP + ("mdmt",),
       disc=[("minim*", "min", "mdmt")]),
    # ---------------------------------------------------------- pesos
    _c("WEIGHT", "empty", "peso en vacío", PESO, disc=[("vacio", "vacia", "empty", "propio", "erection", "montaje")]),
    _c("WEIGHT", "operating", "peso en operación", PESO, disc=[OPE]),
    _c("WEIGHT", "test", "peso en prueba (lleno de agua)", PESO,
       disc=[TEST + ("lleno*", "llena*", "agua", "water", "flooded", "full")]),
    _c("WEIGHT", "lifting", "peso de izado", PESO, disc=[("izado", "izaje", "izar", "lifting", "lift*", "grua", "eslinga*")]),
    # ---------------------------------------------------------- carcasa
    _c("SHELL", "inner_diameter", "diámetro interior de la carcasa", DIAM, excluye=EXT),
    _c("SHELL", "thickness", "espesor de la carcasa", ESP),
    _c("SHELL", "kind", "tipo de carcasa", TIPO),
    _c("SHELL", "s0", "cota de la línea de tangencia inicial de la carcasa", ("tangen*", "tl", "s0"),
       disc=[("inicial", "inferior", "izquierd*", "primera", "bottom", "s0", "inicio", "origen")]),
    _c("SHELL", "s1", "cota de la línea de tangencia final de la carcasa", ("tangen*", "tl", "s1"),
       disc=[("final", "superior", "derech*", "segunda", "top", "s1", "fin")]),
    _c("SHELL", "tangent_length", "longitud entre líneas de tangencia", LONG + ("entre tangentes",),
       deriva=("resta", "SHELL.s1", "SHELL.s0")),
    # ---------------------------------------------------------- fondos
    _c("HEAD", "kind", "tipo de fondo", TIPO),
    _c("HEAD", "type", "tipo de fondo (leído)", TIPO, vocabulario="lecturas"),
    _c("HEAD", "inner_diameter", "diámetro interior del fondo", DIAM, excluye=EXT),
    _c("HEAD", "thickness", "espesor del fondo", ESP),
    _c("HEAD", "depth", "profundidad del fondo", ("profundidad*", "altura*", "alto", "depth", "height", "flecha")),
    _c("HEAD", "s_tangent", "cota de la línea de tangencia del fondo", ("tangen*", "tl"),
       excluye=LONG + ("entre tangentes",)),
    _c("HEAD", "crown_radius", "radio de corona del fondo", ("radio*", "radius", "corona", "crown")),
    # ---------------------------------------------------------- boquillas
    _c("NOZZLE", "dn", "diámetro nominal DN de la boquilla (mm)", SIZE + ("diametro nominal",),
       disc=[("dn", "mm", "milimetr*", "metric*")]),
    _c("NOZZLE", "nps", "tamaño nominal NPS de la boquilla (pulgadas)", SIZE + ("diametro nominal",),
       disc=[("nps", "pulgada*", "inch*")]),
    _c("NOZZLE", "size", "tamaño de la boquilla (leído)", SIZE, vocabulario="lecturas"),
    _c("NOZZLE", "rating_class", "rating de la brida (clase de presión)", RATING),
    _c("NOZZLE", "rating", "rating de la brida (leído)", RATING, vocabulario="lecturas"),
    _c("NOZZLE", "rating_system", "norma del rating de la brida (ASME B16.5, B16.47, EN…)",
       ("norma*", "estandar*", "standard*", "b16*", "sistema*")),
    _c("NOZZLE", "facing", "tipo de cara de la brida (RF, FF, RTJ)", ("cara", "caras", "facing", "face", "rf", "ff", "rtj"),
       disc=[("cara", "caras", "facing", "face", "rf", "ff", "rtj")],
       excluye=("distancia*", "cota", "altura*", "posicion*", "elevacion*")),
    _c("NOZZLE", "flange_type", "tipo de brida (WN, SO, LJ…)", TIPO + ("wn", "so", "welding neck", "slip on", "lap joint"),
       disc=[BRIDA + ("wn", "so", "welding", "slip")], excluye=("cara", "caras", "facing", "face")),
    _c("NOZZLE", "kind", "tipo de conexión (boquilla, boca de hombre…)", TIPO, excluye=BRIDA + ("cara", "facing")),
    _c("NOZZLE", "flange_outer_diameter", "diámetro exterior de la brida", DIAM, disc=[BRIDA]),
    _c("NOZZLE", "neck_outer_diameter", "diámetro exterior del cuello de la boquilla", DIAM, disc=[CUELLO]),
    _c("NOZZLE", "flange_thickness", "espesor de la brida", ESP, disc=[BRIDA]),
    _c("NOZZLE", "neck_thickness", "espesor del cuello de la boquilla", ESP, disc=[CUELLO]),
    _c("NOZZLE", "neck_length", "longitud del cuello de la boquilla", LONG, disc=[CUELLO]),
    _c("NOZZLE", "schedule", "schedule del cuello (SCH)", ("schedule", "sch", "cedula", "sched")),
    _c("NOZZLE", "service", "servicio de la boquilla", ("servicio", "service", "funcion", "uso", "sirve", "para que")),
    _c("NOZZLE", "s", "posición axial de la boquilla (cota a lo largo del eje; en verticales, la elevación)",
       ALT + POS + ("posicion axial",)),
    _c("NOZZLE", "face_s", "cota axial de la cara de la brida", ALT, disc=[("cara", "face")]),
    _c("NOZZLE", "theta", "orientación angular de la boquilla en planta", ANG + POS + ("theta",)),
    _c("NOZZLE", "face_distance", "distancia de la cara de la brida al eje del equipo (proyección)",
       ("proyecc*", "saliente", "projection", "distancia*", "vuelo")),
    _c("NOZZLE", "offset", "desplazamiento lateral de la boquilla respecto al eje", ("offset", "desplaz*", "excentric*", "descentr*")),
    _c("NOZZLE", "r", "distancia radial de la boquilla", ("radial",)),
    _c("NOZZLE", "x", "coordenada X de la boquilla", ("coordenad*",), disc=[("x",)]),
    _c("NOZZLE", "y", "coordenada Y de la boquilla", ("coordenad*",), disc=[("y",)]),
    _c("NOZZLE", "z", "coordenada Z de la boquilla", ("coordenad*",), disc=[("z",)]),
    _c("NOZZLE", "dir_x", "componente X de la dirección de la boquilla", ("direccion*", "vector*"), disc=[("x",)]),
    _c("NOZZLE", "dir_y", "componente Y de la dirección de la boquilla", ("direccion*", "vector*"), disc=[("y",)]),
    _c("NOZZLE", "dir_z", "componente Z de la dirección de la boquilla", ("direccion*", "vector*"), disc=[("z",)]),
    _c("NOZZLE", "elevation", "elevación de la boquilla (leída)", ALT + POS, vocabulario="lecturas"),
    _c("NOZZLE", "orientation", "orientación de la boquilla (leída)", ANG + POS, vocabulario="lecturas"),
    _c("NOZZLE", "projection", "proyección de la boquilla (leída)", ("proyecc*", "saliente", "projection", "distancia*", "vuelo"),
       vocabulario="lecturas"),
    # ---------------------------------------------------------- soportes
    _c("SUPPORT", "kind", "tipo de soporte", TIPO),
    _c("SUPPORT", "type", "tipo de soporte (leído)", TIPO, vocabulario="lecturas"),
    _c("SUPPORT", "role", "función del soporte (fijo o deslizante)", ("fijo", "fija", "desliz*", "sliding", "fixed", "rol", "funcion", "movil")),
    _c("SUPPORT", "thickness", "espesor del soporte", ESP),
    _c("SUPPORT", "width", "ancho del soporte", ("ancho", "anchura", "width"), excluye=("seccion", "perfil")),
    _c("SUPPORT", "section_width", "ancho de la sección del soporte", ("ancho", "anchura", "width"),
       disc=[("seccion", "perfil", "section")]),
    _c("SUPPORT", "section", "sección o perfil del soporte", ("seccion", "perfil", "section", "profile"),
       excluye=("ancho", "anchura", "width")),
    _c("SUPPORT", "axis_height", "altura del eje del equipo sobre la base del soporte", ALT, disc=[("eje", "axis")]),
    _c("SUPPORT", "base_plate_length", "longitud de la placa base del soporte", LONG, disc=[("placa*", "plate")]),
    _c("SUPPORT", "contact_angle", "ángulo de contacto de la silleta", ANG, disc=[("contacto", "contact", "abrazamiento", "abarcado")]),
    _c("SUPPORT", "theta_first", "ángulo del primer soporte", ANG, disc=[("primer*", "first", "inicial")]),
    _c("SUPPORT", "count", "número de soportes", ("numero", "cuantos", "cuantas", "count", "cantidad")),
    _c("SUPPORT", "base_ring_inner_diameter", "diámetro interior del anillo base", DIAM, disc=[ANILLO, INT]),
    _c("SUPPORT", "base_ring_outer_diameter", "diámetro exterior del anillo base", DIAM, disc=[ANILLO, EXT]),
    _c("SUPPORT", "base_ring_thickness", "espesor del anillo base", ESP, disc=[ANILLO]),
    _c("SUPPORT", "outer_diameter_base", "diámetro exterior del faldón en la base", DIAM, disc=[ABAJO],
       excluye=ANILLO + ("perno*", "bulon*")),
    _c("SUPPORT", "outer_diameter_top", "diámetro exterior del faldón arriba", DIAM, disc=[ARRIBA], excluye=ANILLO),
    _c("SUPPORT", "pitch_diameter", "diámetro del círculo de pernos", DIAM + ("circulo de pernos",),
       disc=[("perno*", "bulon*", "pitch", "circulo")]),
    _c("SUPPORT", "projection", "proyección (vuelo) del soporte", ("proyecc*", "vuelo", "saliente", "projection")),
    _c("SUPPORT", "s_base", "cota de la base del soporte", ALT, disc=[ABAJO]),
    _c("SUPPORT", "s_top", "cota superior del soporte", ALT, disc=[ARRIBA]),
    _c("SUPPORT", "s_center", "cota del centro del soporte", ALT + POS, disc=[("centro", "center", "central")]),
    # ---------------------------------------------------------- implantación del equipo
    _c("FRAME", "x", "coordenada X de implantación del equipo", ("coordenad*",), disc=[("x",)]),
    _c("FRAME", "y", "coordenada Y de implantación del equipo", ("coordenad*",), disc=[("y",)]),
    _c("FRAME", "z", "cota de implantación del equipo", ALT + ("coordenad*",), disc=[("z", "cota", "elevacion*", "altura*")]),
    _c("FRAME", "azimuth", "orientación del equipo respecto al norte", ANG + ("norte", "north")),
]

CATALOGO: dict[str, Concepto] = {c.id: c for c in CONCEPTOS}

# Palabras que nombran el tipo de entidad. Las débiles solo cuentan si no aparece ninguna fuerte
# («espesor de la boquilla de la columna» es de la boquilla, no de la carcasa).
ENTIDADES: dict[str, tuple[str, ...]] = {
    "NOZZLE": ("boquilla*", "tobera*", "conexion*", "nozzle*", "tubuladura*", "brida*", "flange*", "cuello*",
               "boca de hombre", "manhole*", "venteo*", "drenaje*"),
    "HEAD": ("fondo", "fondos", "cabeza*", "cabezal*", "casquete*", "head", "heads", "tapa", "tapas"),
    "SHELL": ("carcasa*", "cuerpo*", "virola*", "envolvente*", "shell*", "cilindro*", "casco*"),
    "SUPPORT": ("soporte*", "faldon*", "silleta*", "cuna", "cunas", "pata", "patas", "skirt*", "saddle*", "leg", "legs",
                "apoyo*", "orejeta*", "lug", "lugs", "anillo base", "anillo de base", "placa base"),
    "DESIGN_DATA": PRES + TEMP + ("corros*", "mawp", "mdmt", "sobreespesor*", "codigo de diseno", "datos de diseno",
                                  "condiciones de diseno"),
    "WEIGHT": PESO,
    "FRAME": ("implantac*", "emplazam*", "plot"),
}
ENTIDADES_DEBILES: dict[str, tuple[str, ...]] = {
    "SHELL": ("columna", "recipiente", "tanque", "deposito", "equipo", "vessel", "column", "tank", "drum"),
}

# Pedir «todo» de una entidad: se devuelven todos sus conceptos.
FICHA = ("todo", "todos", "datos", "resumen", "ficha", "informacion", "all", "summary", "detalle*")

# Palabras de posición que filtran claves de entidad (TOP_HEAD, BOTTOM_HEAD, SADDLE_LEFT…).
POSICIONES: dict[tuple[str, ...], tuple[str, ...]] = {
    ("superior", "arriba", "top", "alto"): ("TOP", "UPPER"),
    ("inferior", "abajo", "bottom", "bajo"): ("BOTTOM", "LOWER", "BTM"),
    ("izquierd*", "left"): ("LEFT",),
    ("derech*", "right"): ("RIGHT",),
    ("techo", "roof"): ("ROOF",),
}


@dataclass
class ResultadoConcepto:
    principal: list[Concepto] = field(default_factory=list)   # lo que se responde si hay datos
    grupo: list[Concepto] = field(default_factory=list)       # el grupo entero, por si el principal no tiene datos
    entidades: set[str] = field(default_factory=set)          # tipos de entidad que nombra la pregunta
    ambiguo: bool = False                                      # ganadores de varios tipos y la pregunta no dice cuál
    metodo: str = "DICCIONARIO"                                # DICCIONARIO · FICHA · NINGUNO
    motivo: str = ""


def detectar_entidades(toks: list[str]) -> set[str]:
    fuertes = {e for e, terms in ENTIDADES.items() if alguno(terms, toks)}
    if fuertes:
        return fuertes
    return {e for e, terms in ENTIDADES_DEBILES.items() if alguno(terms, toks)}


def resolver_concepto(pregunta: str, entidades_fijadas: set[str] | None = None) -> ResultadoConcepto:
    """Conceptos que nombra la pregunta. No mira los datos: eso lo hace el resolvedor."""
    toks = tokens(pregunta)
    ents = detectar_entidades(toks) | set(entidades_fijadas or ())
    cands = [c for c in CONCEPTOS if alguno(c.nucleo, toks) and not alguno(c.excluye, toks)]
    if ents:
        cands = [c for c in cands if c.entidad in ents]
    if not cands:
        if ents and alguno(FICHA, toks):
            todos = [c for c in CONCEPTOS if c.entidad in ents]
            return ResultadoConcepto(todos, todos, ents, metodo="FICHA", motivo="pide todos los datos de la entidad")
        return ResultadoConcepto(entidades=ents, metodo="NINGUNO", motivo="ningún término del diccionario")

    puntos = {c.id: sum(1 for g in c.disc if alguno(g, toks)) for c in cands}
    mejor = max(puntos.values())
    grupo = [c for c in cands if puntos[c.id] == mejor]
    if mejor > 0:
        completos = [c for c in grupo if puntos[c.id] == len(c.disc)]
        principal = completos or grupo
    else:
        principal = [c for c in grupo if not c.disc] or grupo
    tipos = {c.entidad for c in principal}
    ambiguo = len(tipos) > 1 and not ents
    motivo = (f"«{', '.join(sorted(tipos))}»: la pregunta no dice de qué elemento" if ambiguo
              else "discriminante presente" if mejor > 0 else "sin discriminante: se devuelve el grupo")
    return ResultadoConcepto(principal, grupo, ents, ambiguo, "DICCIONARIO", motivo)


def filtrar_claves(pregunta: str, claves: list[str]) -> list[str]:
    """Claves (TOP_HEAD, BOTTOM_HEAD…) que encajan con las palabras de posición; todas si no dice ninguna."""
    toks = tokens(pregunta)
    marcas = [m for palabras, ms in POSICIONES.items() if alguno(palabras, toks) for m in ms]
    if not marcas:
        return claves
    elegidas = [k for k in claves if any(m in k.upper() for m in marcas)]
    return elegidas or claves


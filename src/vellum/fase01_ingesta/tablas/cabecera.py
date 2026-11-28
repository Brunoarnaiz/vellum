"""Cabecera de una tabla, papel de cada columna según su rótulo y tipo de tabla."""

from __future__ import annotations

import re
import unicodedata

from .modelo import Table

# ---------------------------------------------------------------- cabecera y papel de cada columna

def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return " ".join(s.upper().replace("\n", " ").split())


_DATA = re.compile(r"^([A-Z]{1,3}\d{1,3}[A-Z]?|\d+([.,/]\d+)?\"?|[+-]?\d[\d.,]*|HOLD|TBD)$", re.I)


HEADER_SCAN = 6     # filas en las que se busca la cabecera


def header_levels(cells: list[list[str]]) -> int:
    """Filas de cabecera (0 a 6): hasta la última de las seis primeras con palabras de cabecera reconocibles
    (MARK, SIZE, RATING…), siempre que no tenga aspecto de datos (marcas, números).

    En las hojas de datos la cabecera de la tabla de boquillas va debajo de una fila de identificación (ITEM Nº
    81V01 · SERVICE VENT) y de un título (NOZZLES MECHANICAL INFORMATION): es la cuarta fila. A partir de la
    cuarta se pide más (tres palabras de cabecera y la mitad de la fila), para que una etiqueta suelta de un
    formulario (DESIGN CODE) no alargue la cabecera."""
    levels = 1
    for i, row in enumerate(cells[:HEADER_SCAN]):
        filled = [c for c in row if c]
        if not filled:
            continue
        data_like = sum(1 for c in filled if _DATA.match(c.strip())) / len(filled)
        n_kw = sum(1 for c in filled if column_role(c) != "UNKNOWN")
        # Una tabla cortada puede empezar por N6, 1, 4", DRAIN, 150#, WN: esa fila es de datos.
        # No se inventa una cabecera ni se usa su última fila para dar papeles a las columnas.
        # Una descripción de datos puede contener una palabra de cabecera (VENTILATION NOZZLE).
        # La primera celda tiene que ser un dato; ITEM Nº / 81V01 sigue siendo identificación.
        if (i == 0 and len(filled) >= 3 and _DATA.fullmatch(filled[0].strip())
                and data_like * len(filled) >= 2 and data_like >= 0.4 and n_kw <= 1):
            return 0
        if data_like >= 0.4 and i > 0:
            break
        if (n_kw / len(filled) >= 0.3) if i < 3 else (n_kw >= 3 and n_kw / len(filled) >= 0.5):
            levels = i + 1
    return max(1, min(levels, len(cells) - 1))


# Papel de una columna según su cabecera. Recoge el vocabulario de cabeceras del extractor
# (extract/vocabulario.yaml, header_roles, vocab-2: inglés, español y alemán) y las plantillas vistas en los planos.
# El texto llega sin acentos y en mayúsculas (_norm: TAMAÑO → TAMANO, Nº → NO, HÖHE → HOHE).
# Gana el primero de la lista que aparezca en la cabecera. Las palabras que solo dicen de qué va la tabla
# (NOZZLE, TUBULADURA, CONNECTION, FLANGE, BRIDA) son débiles: valen MARK o TYPE solo si la cabecera no dice nada
# más (NOZZLE TYPE es TYPE, FLANGE RATING es RATING, NOZZLE SIZE es SIZE, NOZZLE a secas es MARK).
_ROLES = [
    ("X", r"^X( \(MM\))?$|\bX \(MM\)"),
    ("Y", r"^Y( \(MM\))?$|\bY \(MM\)"),
    ("Z", r"^Z( \(MM\))?$|\bZ \(MM\)"),
    ("REINFORCEMENT", r"\b(REINF\w*|REFUERZO|PAD|VERSTARKUNG)\b"),
    ("OD", r"\bO\.? ?D\b\.?|\bOUTSIDE DIAM\w*|\bOUTER DIAM\w*|\bDIAM\w* EXT\w*|\bAUSSEN-?\s*(DURCHMESSER|D)\b"),
    ("REVISION", r"^REV\.?$|^REVISION$|^REVISON$"),
    ("QTY", r"\b(QTY|QUANT|QUANTITY|CANT|CANTIDAD|NO\.? OF|NUMBER|AANTAL|PIECES?|PCS|ANZAHL|STUCK)\b"),
    ("MARK", r"\b(NOZZLE MARK|MARK|MARCA|ITEM|POS|POSITION|TP|TAG|NO|KENNZ\w*)\b"),
    ("RATING", r"\b(RATING|RTG|CLASS|CLASE|PN|LB|LBS|DRUCKSTUFE|NENNDRUCK)\b"),
    ("FACING", r"\b(FACE|FACING|CARA|DICHTFLACHE)\b"),
    ("SIZE", r"\b(SIZE|TAMANO|NPS|DN|DIAM|DIAMETER|NOMINAL|NENNWEITE|DIMENSION)\b"),
    ("SCHEDULE", r"\b(SCH|SCHEDULE|SCHDULE|THK|THICKNESS|ESP|ESPESOR|WT|WALL|WANDSTARKE)\b"),
    ("PROJECTION", r"\b(PROJECTION|PROYECTION|PROJEC|PROYEC\w*|STANDOUT|STAND OUT|LENGTH|LONGITUD|LANGE|RADIUS)\b"),
    ("ORIENTATION", r"\b(ORIENT\w*|ANGLE|DEGREES?|ANGULO|WINKEL|LAGE)\b"),
    ("ELEVATION", r"\b(ELEV\w*|HEIGHT|ALTURA|HOHE|COTA|LEVEL)\b|\bEL\."),
    ("TYPE", r"\b(TYPE|TIPO|TYP)\b"),
    ("STANDARD", r"\b(STANDARD|NORMA|CODE|NORM)\b"),
    ("SERVICE", r"\b(SERVICE|SERVICIO|DESCRIPTION|DESCRIPCION|DESIGNATION|DENOMINACION|OMSCHRIJVING|BEZEICHNUNG|"
                r"VERWENDUNG)\b"),
    ("REMARKS", r"\b(REMARKS?|OBSERV\w*|NOTES?|NOTAS?|OPMERKING|BEMERKUNG\w*|COMMENTS?)\b"),
    ("FORCE", r"\b(FORCES?|FUERZAS?|KRAFT|KRAFTE)\b|^[+-]?\s*F[XYZALCR]\b"),
    ("MOMENT", r"\b(MOMENTS?|MOMENTOS?|MOMENTE)\b|^[+-]?\s*M[XYZTLCR]\b"),
    ("MARK", r"\b(NOZZLES?|TUBULADURAS?|BOQUILLAS?|CONNECTIONS?|CONEXION(ES)?|STUTZEN)\b"),       # débiles
    ("TYPE", r"\b(FLANGE|BRIDA|FLANSCH)\b"),
]
_ROLES_RX = [(role, re.compile(rx)) for role, rx in _ROLES]


def column_role(header: str, exclude: frozenset[str] = frozenset()) -> str:
    """Papel de la columna según su cabecera (el primero de _ROLES que aparece); UNKNOWN si ninguno. `exclude`:
    papeles que no puede tener (una segunda columna MARK que en realidad es NOZZLE TYPE)."""
    h = _norm(header)
    if not h:
        return "UNKNOWN"
    for role, rx in _ROLES_RX:
        if role not in exclude and rx.search(h):
            return role
    return "UNKNOWN"


_KINDS = [
    ("WELD_ORIENTATION", r"COSTURA|WELD ORIENT|WELD SEAM"),
    ("TERMINAL_POINTS", r"TERMINAL POINT"),
    ("NOZZLE_LOADS", r"NOZZLE LOAD|LOADS ON NOZZLE|CARGAS EN (BOQUILLAS|TUBULADURAS)|ALLOWABLE (NOZZLE )?LOAD|\bFX\b.*\bMX\b"
                     r"|\bFORCES?\b.*\bMOMENTS?\b|\bFUERZAS?\b.*\bMOMENTOS?\b"),
    ("FOUNDATION_LOADS", r"FOUNDATION|FUNDACI|CIMENTACI|BASE OF SUPPORT|LOADS IN THE BASE|ANCHOR"),
    ("NOZZLE_SCHEDULE", r"NOZZLE|TUBULADURA|BOQUILLA|CONNECTION|STOMPENLIJST|STUTZEN"),
    ("DESIGN_DATA", r"DESIGN DATA|DATOS DE DISENO|DESIGN PRESSURE|DESIGN CODE|PRESION DE DISENO"),
    ("WEIGHTS", r"WEIGHT|PESO|GEWICHT"),
    ("MATERIALS", r"MATERIAL SPEC|MATERIALES|CONSTRUCTION MATERIAL|WERKSTOFF|MATERIAL"),
    ("BOM", r"BILL OF MATERIAL|LISTA DE MATERIALES|PARTS LIST"),
    ("PLATFORMS", r"PLATFORM|PLATAFORMA"),
    ("ACCESSORIES", r"ACCESSOR|TOEBEHOREN|ACCESORIO"),
    ("COG", r"CENTER OF GRAVITY|CENTRE OF GRAVITY|C\.O\.G|CENTRO DE GRAVEDAD"),
    ("PROCESS_DATA", r"PROCESS DATA|OPERATING DATA|OPERATING CONDITION"),
    ("REFERENCE_DOCS", r"REFERENCE DOC|DOCUMENTOS DE REFERENCIA|DRAWING LIST|LISTA DE PLANOS|REFERENCE DRAWING"),
    ("NOTES", r"^NOTES|^NOTAS|GENERAL NOTES"),
]
_KINDS_RX = [(k, re.compile(rx)) for k, rx in _KINDS]


def table_kind(table: Table, title: str | None) -> str:
    """Tipo de tabla. Manda lo que dice la propia tabla (su rótulo interior y su cabecera); el texto de encima
    (`title`) solo decide si la tabla no dice nada: una hoja DESIGN DATA debajo del rótulo de la tabla de boquillas
    es DESIGN_DATA, no NOZZLE_SCHEDULE."""
    roles = set(table.column_roles)
    if {"X", "Y", "Z"} <= roles:
        return "TERMINAL_POINTS"
    if "MARK" in roles and roles & {"FORCE", "MOMENT"}:
        return "NOZZLE_LOADS"

    def by_text(text: str) -> str | None:
        # Gana el tipo que aparece antes en el texto: el título va delante y lo de después es contenido («WEIGHT &
        # CAPACITY / Shell + Heads + Nozzles…» es de pesos, no de boquillas). A igual posición, el orden de _KINDS.
        hits = []
        for order, (kind, rx) in enumerate(_KINDS_RX):
            m = rx.search(text)
            if not m or (kind == "MATERIALS" and "MARK" in roles and "SIZE" in roles):
                continue
            hits.append((m.start(), order, kind))
        return min(hits)[2] if hits else None

    own = by_text(_norm(" ".join(filter(None, [table.inner_title or "", " ".join(table.header)]))))
    if own:
        return own
    if "MARK" in roles and "SIZE" in roles and roles & {"RATING", "FACING", "SCHEDULE", "PROJECTION"}:
        return "NOZZLE_SCHEDULE"
    return by_text(_norm(title or "")) or "UNKNOWN"

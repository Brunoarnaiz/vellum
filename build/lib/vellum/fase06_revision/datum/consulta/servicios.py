"""Búsqueda de boquillas por su servicio (NOZZLE.service), el único texto libre de extracted_fields.

1. Basura fuera: el extractor mete a veces chapas, fondos o ratings como servicio («ESP. 18 X 3224…»,
   «FONDO SEMI-ELIPTICO…», «150#», «NEW)»). Esos textos no se buscan.
2. Glosario español → inglés (los planos están en inglés): «alimentación» busca FEED.
3. Polaridad: si la pregunta dice entrada, se descartan los servicios que dicen salida y no entrada (y lo mismo
   con venteo/drenaje y arriba/abajo). Con Qwen, INLET y OUTLET están a 0,74: el vector no los separa.
4. Puntuación léxica: cuántos términos de la pregunta aparecen en el servicio. El vector solo desempata dentro de
   los que ya coinciden; si nada coincide, propone candidatos pero nunca da uno por bueno.
"""

from __future__ import annotations

import re

from .texto import alguno, normalizar, tokens

GLOSARIO: dict[str, tuple[str, ...]] = {
    "entrada": ("inlet", "in"), "salida": ("outlet", "out"), "alimentacion": ("feed",), "reflujo": ("reflux",),
    "vapor": ("vapor", "vapour"), "liquido": ("liquid", "liq"), "venteo": ("vent*",), "drenaje": ("drain*",),
    "boca de hombre": ("manhole*",), "registro": ("manhole*", "handhole*"), "nivel": ("level",),
    "presion": ("pressure",), "temperatura": ("temperature", "temp"), "muestra": ("sample*",),
    "muestreo": ("sample*",), "instrumento": ("instrument*",), "instrumentos": ("instrument*",),
    "transmisor": ("transmit*",), "manometro": ("gauge*", "pressure gauge*"), "termometro": ("thermomet*",),
    "seguridad": ("psv", "safety", "relief"), "valvula de seguridad": ("psv", "safety", "relief"),
    "calentador": ("heater*", "preheater*"), "resistencia": ("heater*",), "rebose": ("overflow",),
    "purga": ("purge", "blowdown"), "utilidades": ("utility", "utilities"), "techo": ("roof",),
    "fondo": ("bottom",), "cabeza": ("top", "overhead"), "faldon": ("skirt",), "reserva": ("reserve", "spare"),
    "prueba": ("test",), "tubo de nivel": ("standpipe", "stand pipe"), "retorno": ("return",),
    "recirculacion": ("recirc*",), "succion": ("suction",), "descarga": ("discharge",), "agua": ("water",),
    "nitrogeno": ("nitrogen", "n2"), "piel": ("skin",), "diferencial": ("dp", "differential"),
    "electrico": ("electric*", "eletric*"), "ventilacion": ("ventilation", "vent*"),
}

# Cada par: (lado A, lado B). Términos ya normalizados (español e inglés).
POLARIDAD: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("entrada", "inlet", "in", "alimentacion", "feed", "succion", "suction"),
     ("salida", "outlet", "out", "descarga", "discharge")),
    (("venteo", "vent*"), ("drenaje", "drain*")),
    (("cabeza", "top", "overhead", "roof", "techo", "superior"), ("fondo", "bottom", "inferior")),
]

_BASURA = re.compile(r"\bESP\.|\bTHK\b|FONDO\s+SEMI|SEMI-?ELL|SEMI-?ELIP|STRAIGHT\s+FLG|^\W*\d+\s*#?\W*$|^\W*NEW\W*$",
                     re.IGNORECASE)


def es_basura(servicio: str | None) -> bool:
    s = (servicio or "").strip()
    if len(s) < 3 or _BASURA.search(s):
        return True
    letras = sum(ch.isalpha() for ch in s)
    cifras = sum(ch.isdigit() for ch in s)
    return letras == 0 or cifras > letras


def terminos_consulta(consulta: str) -> list[tuple[str, tuple[str, ...]]]:
    """[(término de la pregunta, alternativas en inglés y español)]. Las frases del glosario van primero."""
    norm = " " + " ".join(tokens(consulta)) + " "
    out: list[tuple[str, tuple[str, ...]]] = []
    usados: set[str] = set()
    for es in sorted(GLOSARIO, key=lambda k: -len(k)):
        if f" {es} " in norm or (" " not in es and re.search(rf" {es}s? ", norm)):
            out.append((es, (es,) + GLOSARIO[es]))
            usados.update(es.split())
    for t in tokens(consulta):
        if t not in usados and len(t) > 2 and t not in _VACIAS:
            out.append((t, (t,)))
    return out


_VACIAS = {"de", "del", "la", "el", "los", "las", "que", "cual", "cuales", "boquilla", "boquillas", "tobera",
           "conexion", "nozzle", "nozzles", "para", "con", "por", "una", "uno", "hay", "tiene", "donde", "esta",
           "rev", "revision", "servicio", "service"}


def lado(toks: list[str], polo: tuple[str, ...]) -> bool:
    return alguno(polo, toks)


def contradice(consulta_toks: list[str], servicio_toks: list[str]) -> bool:
    """El servicio dice lo contrario que la pregunta (salida cuando se pide entrada) y no lo que pide."""
    for a, b in POLARIDAD:
        pide_a, pide_b = lado(consulta_toks, a), lado(consulta_toks, b)
        tiene_a, tiene_b = lado(servicio_toks, a), lado(servicio_toks, b)
        if pide_a and not pide_b and tiene_b and not tiene_a:
            return True
        if pide_b and not pide_a and tiene_a and not tiene_b:
            return True
    return False


def puntuar(consulta: str, servicio: str) -> int:
    """Términos de la pregunta presentes en el servicio; -1 si lo contradice."""
    qt = [normalizar(t) for t in tokens(consulta)]
    st = tokens(servicio)
    if contradice(qt, st):
        return -1
    return sum(1 for _, alts in terminos_consulta(consulta) if alguno(alts, st))

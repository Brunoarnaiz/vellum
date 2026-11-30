"""De las notas de los planos y especificaciones a parámetros de regla, con cita literal.

Las notas generales de una hoja de datos («V.5 The minimum distance… shall be the largest of 100mm or four
times the wall thickness») son reglas de diseño del proyecto. Este módulo las reconoce con **plantillas**:
cada plantilla es un patrón y los parámetros que rellena. Así un proyecto nuevo no se programa: sus notas
se leen, cada coincidencia queda como :class:`ExtractedRule` con su texto, y un ingeniero la aprueba una vez.

Lo que ninguna plantilla reconoce se devuelve en ``unmatched`` para revisión humana (o para un LLM que
proponga una ficha nueva; nunca se aplica sin aprobar).

Seguridad: el texto de un PDF es un dato. Aquí solo se buscan patrones fijos; nada del texto se ejecuta.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

from vellum.fase03_inferencia.reglas.base import Params, Scope

_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "uno": 1, "dos": 2, "tres": 3,
          "cuatro": 4, "cinco": 5, "seis": 6}


def _num(s: str) -> float:
    s = s.strip().lower()
    if s in _WORDS:
        return float(_WORDS[s])
    s = s.replace("″", "").replace('"', "").replace("”", "")
    if re.fullmatch(r"\d+\s+\d/\d", s):  # 2 1/2
        a, b = s.split()
        n, d = b.split("/")
        return float(a) + float(n) / float(d)
    if re.fullmatch(r"\d/\d", s):
        n, d = s.split("/")
        return float(n) / float(d)
    return float(s.replace(",", "."))


@dataclass
class Template:
    id: str
    title: str
    pattern: re.Pattern
    build: Callable[[re.Match], dict[str, Any]]


@dataclass
class ExtractedRule:
    template: str
    title: str
    params: dict[str, Any]
    text: str  # frase literal del plano
    doc: str | None = None
    approved: bool = False


@dataclass
class NotesResult:
    rules: list[ExtractedRule] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)

    def to_params(self, params: Params, scope: Scope = Scope.PROJECT, only_approved: bool = False) -> Params:
        for r in self.rules:
            if only_approved and not r.approved:
                continue
            cite = f"{r.doc + ': ' if r.doc else ''}«{r.text.strip()[:160]}»"
            for k, v in r.params.items():
                params.set(k, v, scope, cite)
        return params


_N = r"(\d+(?:[.,]\d+)?(?:\s+\d/\d)?|\d/\d|one|two|three|four|five|six|uno|dos|tres|cuatro|cinco|seis)"
_F = re.IGNORECASE | re.DOTALL

TEMPLATES: list[Template] = [
    Template("WELD_MIN_DISTANCE", "Distancia mínima entre soldaduras",
             re.compile(r"distance\s+to\s+be\s+maintained\s+between\s+welds.*?largest\s+of\s+" + _N +
                        r"\s*mm\s+or\s+" + _N + r"\s+times\s+the\s+wall\s+thickness", _F),
             lambda m: {"weld_min_distance_mm": _num(m.group(1)), "weld_min_distance_t_factor": _num(m.group(2))}),
    Template("LWN_BY_SIZE", "Cuello largo (LWN) hasta un tamaño",
             re.compile(r"nozzles?\s+up\s*to\s+" + r"(\d+(?:[.,]\d+)?)\s*(?:\"|”|″|in(?:ch(?:es)?)?)?\s*size\s+"
                        r"shall\s+be\s+LWN", _F),
             lambda m: {"lwn_max_nps": _num(m.group(1)), "flange_type_above_lwn": "WN"}),
    Template("LWN_BY_SIZE_FORGED", "Cuello largo forjado hasta un tamaño",
             re.compile(r"flanged\s+nozzles\s+through\s+(\d+(?:[.,]\d+)?)\s*inch\s+size\s+inclusive\s+shall\s+be\s+"
                        r"forged\s+steel\s+long\s+welding\s+necks", _F),
             lambda m: {"lwn_max_nps": _num(m.group(1)), "flange_type_above_lwn": "WN"}),
    Template("B1647_ABOVE", "Bridas grandes según B16.47",
             re.compile(r"flanges\s+larger\s+than\s+(\d+)\s*inch\s+NPS\s+shall\s+be\s+specified\s+in\s+accordance"
                        r"\s+with\s+ASME\s+B16\.47\s+Series\s+([AB])", _F),
             lambda m: {"b1647_above_nps": _num(m.group(1)), "b1647_series": m.group(2).upper()}),
    Template("HEADS_2_1", "Fondos 2:1",
             re.compile(r"heads?\s+shall\s+be\s+2\s*:\s*1\s+semi[- ]?ellipsoidal", _F),
             lambda m: {"default_head_type": "ellipsoidal_2_1"}),
    Template("STRAIGHT_FLANGE_MIN", "Pestaña recta mínima",
             re.compile(r"straight\s+flange\s+of\s+(\d+(?:[.,]\d+)?)\s*mm\s+minimum", _F),
             lambda m: {"straight_flange_min_mm": _num(m.group(1))}),
    Template("THREADS_PROTRUSION", "Hilos por fuera de la tuerca",
             re.compile(r"at\s+least\s+" + _N + r"\s+threads?\s+protrusion", _F),
             lambda m: {"threads_protrusion": int(_num(m.group(1)))}),
    Template("ANCHOR_ALLOWABLE", "Tensiones admisibles de pernos de anclaje",
             re.compile(r"anchor\s+bolt\s+design.*?allowable\s+tensile\s+stress\s*:?\s*(\d+(?:[.,]\d+)?)\s*MPa.*?"
                        r"allowable\s+shear\s+stress\s*:?\s*(\d+(?:[.,]\d+)?)\s*MPa", _F),
             lambda m: {"anchor_allow_tension_mpa": _num(m.group(1)), "anchor_allow_shear_mpa": _num(m.group(2))}),
    Template("GASKET_SPIRAL", "Juntas espirometálicas",
             re.compile(r"gaskets?\s+shall\s+be\s+spiral\s+wound", _F),
             lambda m: {"gasket_type": "spiral_wound"}),
    Template("BOLT_HOLES_STRADDLE", "Agujeros a caballo de los ejes",
             re.compile(r"(bolt\s+holes\s+shall\s+straddle|bolting\s+shall\s+straddle|agujeros\s+ir[aá]n\s+a\s+"
                        r"caballo)", _F),
             lambda m: {"bolt_holes_straddle": True}),
    Template("PROJECTION_FROM_AXIS", "Proyecciones desde el eje del equipo",
             re.compile(r"(projections?.{0,60}?(?:measured\s+)?from\s+the\s+(?:vessel\s+)?cent(?:er|re)\s*line|"
                        r"dimension\s+\"?L\"?\s+is\s+from\s+the\s+vessel\s+cent(?:er|re)\s*line|"
                        r"projections?\s+of\s+the\s+connections\s+will\s+be\s+from\s+the\s+face\s+of\s+the\s+flange"
                        r"\s+to\s+the\s+central\s+axis)", _F),
             lambda m: {"projection_reference": "axis"}),
    Template("DIMENSIONS_MM", "Cotas en milímetros salvo indicación",
             re.compile(r"(all\s+)?dimensions\s+(are\s+)?in\s+(mm|mil[ií]metros|millimetres|millimeters)", _F),
             lambda m: {"default_length_unit": "mm"}),
    Template("NOZZLES_ON_HOLD", "Datos de boquillas pendientes",
             re.compile(r"nozzle.{0,80}?(on\s+hold|to\s+be\s+confirmed)", _F),
             lambda m: {"nozzle_data_on_hold": True}),
    Template("PED", "Marcado CE según la PED",
             re.compile(r"PED\s+2014/68/EU", _F),
             lambda m: {"ped_applies": True}),
]


def split_notes(text: str) -> list[str]:
    """Separa un bloque de notas por numeración (``V.5``, ``2.-``, ``N4.``, ``a)``) o por línea en blanco."""
    t = text.replace("\r", "")
    parts = re.split(r"\n\s*(?=(?:[A-Z]{1,3}\.\d+|\d+\s*[.-]+|[A-Z]\)|[a-z]\)|N\d+\.)\s)", t)
    out = []
    for p in parts:
        for q in re.split(r"\n\s*\n", p):
            q = " ".join(q.split())
            if q:
                out.append(q)
    return out


def extract_rules(text: str, doc: str | None = None) -> NotesResult:
    res = NotesResult()
    for note in split_notes(text):
        hit = False
        for tpl in TEMPLATES:
            m = tpl.pattern.search(note)
            if m:
                res.rules.append(ExtractedRule(tpl.id, tpl.title, tpl.build(m), note, doc))
                hit = True
        if not hit and len(note) > 20:
            res.unmatched.append(note)
    return res

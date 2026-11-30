"""Reglas de texto (equipo) y de documento: tipo, plantilla y TAG del contenido."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher

from ..nombres import equipment_id_for
from .modelo import CLASS_FAMILY, DocEvidence, Line, Proposal, norm

# ---------------------------------------------------------------- reglas de texto

@dataclass(frozen=True)
class Rule:
    label: str
    value: str
    pattern: str
    base: float                     # confianza con una sola aparición
    cap: float                      # confianza máxima por muchas apariciones
    exclude: str | None = None      # líneas que casan pero no cuentan (campos de formulario, menciones ajenas)

    @property
    def rx(self) -> re.Pattern:
        return _compiled(self.pattern)


_RX: dict[str, re.Pattern] = {}


def _compiled(p: str) -> re.Pattern:
    if p not in _RX:
        _RX[p] = re.compile(p)
    return _RX[p]


# Palabras sobre texto normalizado (norm). \b no vale con comillas y almohadillas: se usa (?<![A-Z]) / (?![A-Z]).
W = r"(?<![A-Z0-9])"
E = r"(?![A-Z])"
# Campos de formulario de las HDM que aparecen en todas (piden los datos de cada tipo de soporte) y menciones que no
# describen el soporte del equipo: sillas de transporte, boquillas «saddle type», refuerzos, patas del techo flotante.
SUPPORT_NOISE = (r"PER (SADDLE|LEG)|(SKIRT|LEG|SADDLE) & BASE|TRANSPORT SADDLE|SADDLE TYPE|SADDLES? REINF|"
                 r"(LANDING|ADJUSTABLE|POSITION|LOW|ROOF|FLOATING) LEGS?|LEG (SLEEVE|STORAGE)|WELD LEG|BOTTOM OF SKIRT")
SUPPORT_WORDS = re.compile(W + r"(SKIRT|FALDON|LEGS?|PATAS|SADDLES?|SILLAS|SILLETAS|BRACKETS?|MENSULAS)" + E)
TITLE = W + r"(DATA ?SHEET FOR|HOJA DE DATOS (DE|PARA)|ARRANGEMENT (DRAWING )?FOR|SERVICE|SERVICIO)"
COLUMN_SERVICE = (W + r"(STRIPPER|ABSORBER|ABSORBEDOR|FRACTIONATOR|FRACCIONADOR|RECTIFIER|SPLITTER|DEBUTANIZER|"
                  r"DEETHANIZER|DEPROPANIZER|DEMETHANIZER|REGENERATOR|DISTILLATION|DESTILACION|COLUMNA DE|KOLONNE)" + E)
RULES: list[Rule] = [
    # ---- clase: nombres de servicio y piezas que solo tiene ese tipo de equipo
    # El nombre del servicio cuenta fuerte en el título del documento; suelto puede ser otro equipo citado
    Rule("EQUIPMENT_CLASS", "COLUMN", TITLE + r".{0,40}" + COLUMN_SERVICE, 0.90, 0.95),
    Rule("EQUIPMENT_CLASS", "COLUMN", COLUMN_SERVICE, 0.55, 0.75),
    Rule("EQUIPMENT_CLASS", "VESSEL", TITLE + r".{0,40}" + W + r"(K\.? ?O\.? DRUM|DRUM|VESSEL|SEPARATOR|ACCUMULATOR|"
         r"RECEIVER|SEPARADOR|ACUMULADOR|DEPOSITO|RECIPIENTE)" + E, 0.90, 0.95),
    Rule("EQUIPMENT_CLASS", "COLUMN", W + r"(TRAYS? ?#? ?N?[O°º]?\.? ?\d|TRAY (SPACING|DIAMETER|NUMBERS?|RING|SUPPORTS?)|"
         r"NUMBER OF TRAYS|TRAYS \+|DOWNCOMER|BANDEJA|PLATO ?N?[O°º]?\.? ?\d|SCHOTELS?)", 0.80, 0.92),
    Rule("EQUIPMENT_CLASS", "COLUMN", W + r"(SECTION FROM|SECCION DESDE|FROM [+-]? ?\d[\d.,]* TO [+-]? ?\d)", 0.60, 0.75),
    Rule("EQUIPMENT_CLASS", "COLUMN", W + r"(PACKED BED|STRUCTURED PACKING|RANDOM PACKING|RELLENO ESTRUCTURADO)" + E,
         0.70, 0.80),
    Rule("EQUIPMENT_CLASS", "TANK", W + r"API[ -]?(STD\.? )?650" + E, 0.85, 0.95),
    Rule("EQUIPMENT_CLASS", "TANK", W + r"(STORAGE TANK|FIXED ROOF|FLOATING ROOF|CONE ROOF|DOME ROOF|DOMO ROOF|"
         r"ANNULAR (PLATE|RING)|TANK ?(SHELL|BOTTOM|ROOF|DIAMETER)|TANQUE|EN ?14015|TANKBODEN)" + E, 0.80, 0.92),
    Rule("EQUIPMENT_CLASS", "PUMP", W + r"(API[ -]?610|CENTRIFUGAL PUMP|BOMBA CENTRIFUGA|PUMP DATA ?SHEET)" + E,
         0.85, 0.92),
    Rule("EQUIPMENT_CLASS", "COMPRESSOR", W + r"(API[ -]?61[78]|CENTRIFUGAL COMPRESSOR|RECIPROCATING COMPRESSOR|"
         r"COMPRESSOR DATA ?SHEET|COMPRESOR)" + E, 0.80, 0.92),
    Rule("EQUIPMENT_CLASS", "HORIZONTAL_VESSEL", W + r"(HORIZONTAL (VESSELS?|DRUM)|RECIPIENTE HORIZONTAL)" + E,
         0.80, 0.90),
    Rule("EQUIPMENT_CLASS", "VERTICAL_VESSEL", W + r"(VERTICAL (VESSELS?|DRUM)|RECIPIENTE VERTICAL)" + E, 0.60, 0.75),
    # ---- soporte
    Rule("SUPPORT_TYPE", "SKIRT", W + r"(SKIRT|FALDON|FALDA|ZARGE)" + E, 0.80, 0.92, SUPPORT_NOISE),
    Rule("SUPPORT_TYPE", "LEGS", W + r"(LEGS|PATAS|\(LEGS?\)|\"LEGS?\"|SUPPORT LEGS?|LEG SUPPORT|STANDBEINE)" + E,
         0.75, 0.90, SUPPORT_NOISE),
    Rule("SUPPORT_TYPE", "SADDLES", W + r"(SADDLES?|SILLAS?|SILLETAS?|ZADELS?|SATTEL)" + E, 0.75, 0.92, SUPPORT_NOISE),
    Rule("SUPPORT_TYPE", "FLAT_BOTTOM_ANCHORED", W + r"(FLAT BOTTOM|FONDO PLANO|ANNULAR (PLATE|RING)|BOTTOM PLATES?|"
         r"TANK ?BOTTOM|ANCHOR CHAIRS?)" + E, 0.70, 0.85),
    Rule("SUPPORT_TYPE", "BASEPLATE_SKID", W + r"(SKID|BANCADA|GRUNDRAHMEN)" + E, 0.70, 0.85),
    # ---- norma de diseño
    Rule("DESIGN_CODE", "ASME_VIII", W + r"ASME[^A-Z0-9]{0,3}(SEC(TION|CION|\.)?\s*)?(VIII|8)" + E, 0.85, 0.95),
    Rule("DESIGN_CODE", "EN_13445", W + r"(EN|UNE[- ]EN)[ -]?13445", 0.85, 0.95),
    Rule("DESIGN_CODE", "API_650", W + r"API[ -]?(STD\.? )?650" + E, 0.85, 0.95),
    Rule("DESIGN_CODE", "API_610", W + r"API[ -]?610" + E, 0.85, 0.95),
    Rule("DESIGN_CODE", "API_617", W + r"API[ -]?617" + E, 0.85, 0.95),
    Rule("DESIGN_CODE", "OTHER", W + r"(EN ?14015|AD[ -]?2000|AD[ -]MERKBLATT|PD[ -]?5500|BS[ -]?5500|CODAP|"
         r"STOOMWEZEN|RTOD)", 0.75, 0.90),
    # ---- bridas
    Rule("FLANGE_STANDARD", "ASME_B16_5", W + r"(ASME|ANSI)\s*B\s*16[.,]5", 0.85, 0.95),
    Rule("FLANGE_STANDARD", "ASME_B16_5", r"\d\s*(#|LBS?\b)|(CLASS|CL\.?)\s*(150|300|600|900|1500|2500)" + E
         + r"|" + W + r"(150|300|600|900|1500|2500)\s*#", 0.70, 0.90),
    Rule("FLANGE_STANDARD", "EN_1092_1", W + r"(EN|UNE[- ]EN|DIN[ -]?EN)[ -]?1092", 0.85, 0.95),
    Rule("FLANGE_STANDARD", "EN_1092_1", W + r"PN\s?\d{1,3}" + E, 0.65, 0.85),
]
VESSEL_WORDS = re.compile(W + r"(K\.? ?O\.? DRUM|KNOCK.?OUT|DRUM|VESSELS?|RECIPIENTE|DEPOSITO|BEHALTER|VAT)" + E)
DOC_WEIGHT = {"GA": 1.0, "ORIENTATION": 0.9, "STRUCTURE": 0.8, "DATASHEET": 0.75}
FAMILY_FROM_FOLDER = {"vessels": "STATIC", "mechanical": "ROTATING"}
TAG_LETTER_CLASS = {"C": "COLUMN", "T": "TANK", "P": "PUMP", "K": "COMPRESSOR"}
TAG_LETTER_FAMILY = {"C": "STATIC", "V": "STATIC", "T": "STATIC", "D": "STATIC", "P": "ROTATING", "K": "ROTATING"}


def tag_letter(tag: str) -> str | None:
    """Letra de tipología del TAG: BF-C-0001 → C, 80V01 → V, 62T02 → T, BU-V-110 → V."""
    m = re.match(r"^[A-Z]{1,3}-([A-Z])-\d", tag or "") or re.match(r"^\d{1,3}([A-Z])\d", tag or "")
    return m.group(1) if m else None


def _hits(evs: list[DocEvidence], rule: Rule) -> list[tuple[DocEvidence, Line]]:
    out = []
    noise = _compiled(rule.exclude) if rule.exclude else None
    for ev in evs:
        for ln in ev.all_lines():
            n = norm(ln.text)
            if not rule.rx.search(n):
                continue
            if noise and noise.search(n):
                continue
            if rule.label == "SUPPORT_TYPE" and len({m.group(1)[:3] for m in SUPPORT_WORDS.finditer(n)}) >= 2:
                continue            # nota que enumera tipos de soporte («SADDLES, LEGS, BRACKETS…»)
            out.append((ev, ln))
    return out


def _doc_priority(ev: DocEvidence) -> int:
    return {"GA": 0, "DATASHEET": 1, "ORIENTATION": 2, "STRUCTURE": 3}.get(ev.doc_type, 4)


@dataclass
class _Score:
    conf: float
    hits: int
    docs: int
    best: tuple[DocEvidence, Line] | None
    why: str = ""


def _score_rules(evs: list[DocEvidence]) -> dict[str, dict[str, _Score]]:
    """Confianza de cada valor de cada etiqueta: las reglas que lo apoyan se combinan (1 − Π(1 − c))."""
    per: dict[tuple[str, str], list[tuple[float, list]]] = defaultdict(list)
    for rule in RULES:
        hits = _hits(evs, rule)
        if not hits:
            continue
        w = max(DOC_WEIGHT.get(ev.doc_type, 0.6) for ev, _ in hits)
        docs = {ev.doc_id for ev, _ in hits}
        c = min(rule.cap, rule.base * w + 0.03 * (len(hits) - 1) + 0.05 * (len(docs) - 1))
        per[(rule.label, rule.value)].append((c, hits))
    out: dict[str, dict[str, _Score]] = defaultdict(dict)
    for (label, value), items in per.items():
        prod = 1.0
        for c, _ in items:
            prod *= 1 - c
        hits = [h for _, hs in items for h in hs]
        best = min(hits, key=lambda h: (_doc_priority(h[0]), len(h[1].text)))
        out[label][value] = _Score(min(0.95, 1 - prod), len(hits), len({ev.doc_id for ev, _ in hits}), best)
    return out


def _derive(scores: dict[str, dict[str, _Score]], evs: list[DocEvidence]) -> None:
    """Deducciones de ingeniería dentro de la misma fuente: orientación del recipiente por su soporte y soporte del
    tanque de fondo plano."""
    cls = scores.setdefault("EQUIPMENT_CLASS", {})
    sup = scores.setdefault("SUPPORT_TYPE", {})
    titled_vessel = cls.pop("VESSEL", None)       # «DATASHEET FOR … K.O. DRUM»: recipiente; la orientación la da el soporte
    if titled_vessel and "COLUMN" in cls and cls["COLUMN"].conf < 0.9:
        del cls["COLUMN"]
    strong = {v for v, s in cls.items() if s.conf >= 0.6 and v in ("COLUMN", "TANK", "PUMP", "COMPRESSOR")}
    vessel_hits = [(ev, ln) for ev in evs for ln in ev.all_lines() if VESSEL_WORDS.search(norm(ln.text))]
    if not strong:
        sad = sup.get("SADDLES")
        vert = max((sup[k] for k in ("LEGS", "SKIRT") if k in sup), key=lambda s: s.conf, default=None)
        boost = 0.10 if titled_vessel else (0.05 if vessel_hits else 0.0)
        if sad and (not vert or sad.conf >= vert.conf):
            prev = cls.get("HORIZONTAL_VESSEL")
            c = min(0.9, sad.conf * 0.9 + boost)
            cls["HORIZONTAL_VESSEL"] = _Score(1 - (1 - c) * (1 - (prev.conf if prev else 0)), sad.hits, sad.docs,
                                              prev.best if prev else sad.best, "soporte en sillas")
        elif vert:
            prev = cls.get("VERTICAL_VESSEL")
            c = min(0.85, vert.conf * 0.85 + boost)
            cls["VERTICAL_VESSEL"] = _Score(1 - (1 - c) * (1 - (prev.conf if prev else 0)), vert.hits, vert.docs,
                                            prev.best if prev else vert.best, "soporte vertical sin platos ni tanque")
    tank = cls.get("TANK")
    if tank and tank.conf >= 0.6 and not any(sup.get(k) and sup[k].conf >= 0.6 for k in ("SKIRT", "LEGS", "SADDLES")):
        prev = sup.get("FLAT_BOTTOM_ANCHORED")
        c = min(0.85, tank.conf * 0.85)
        sup["FLAT_BOTTOM_ANCHORED"] = _Score(1 - (1 - c) * (1 - (prev.conf if prev else 0)), tank.hits, tank.docs,
                                             prev.best if prev else tank.best, "tanque de fondo plano")
    for k in ("LEGS", "SKIRT", "SADDLES"):     # en un tanque las patas son del techo flotante, no del soporte
        if tank and tank.conf >= 0.8 and k in sup and sup[k].conf < 0.8:
            del sup[k]


def rules_equipment(tag: str, evs: list[DocEvidence]) -> list[Proposal]:
    eid = equipment_id_for(tag)
    out: list[Proposal] = []
    letter = tag_letter(tag)
    if letter in TAG_LETTER_CLASS:
        out.append(Proposal("EQUIPMENT", "EQUIPMENT_CLASS", TAG_LETTER_CLASS[letter], "TAG", 0.55, eid,
                            evidence_text=f"letra «{letter}» del TAG {tag}"))
    if letter in TAG_LETTER_FAMILY:
        out.append(Proposal("EQUIPMENT", "FAMILY", TAG_LETTER_FAMILY[letter], "TAG", 0.55, eid,
                            evidence_text=f"letra «{letter}» del TAG {tag}"))
    folders = Counter((ev.doc.get("source_folder") or "").split("/")[0].lower() for ev in evs)
    for folder, fam in FAMILY_FROM_FOLDER.items():
        if folders.get(folder):
            out.append(Proposal("EQUIPMENT", "FAMILY", fam, "FOLDER", 0.60, eid, evidence_text=f"carpeta {folder}/"))

    text_evs = [ev for ev in evs if ev.doc_type in DOC_WEIGHT and ev.doc.get("file_ext") == "pdf"]
    scores = _score_rules(text_evs)
    _derive(scores, text_evs)
    # Una fuente no discrepa consigo misma: por etiqueta, las reglas proponen solo su valor más fuerte; si otro valor
    # también aparece, la confianza baja y queda dicho en la evidencia.
    for label, vals in scores.items():
        if not vals:
            continue
        ranked = sorted(vals.items(), key=lambda kv: kv[1].conf, reverse=True)
        value, s = ranked[0]
        conf = s.conf
        ev_txt = ""
        if s.best:
            ev_txt = f"{s.best[1].text.strip()[:140]} ({s.hits} veces en {s.docs} documentos)"
        if s.why:
            ev_txt = f"{s.why}: {ev_txt}"
        if len(ranked) > 1:
            v2, s2 = ranked[1]
            conf = max(0.3, conf - 0.5 * s2.conf * min(1.0, s2.hits / max(1, s.hits)))
            ev_txt += f"; también aparece {v2} ({s2.hits} veces)"
        ev, ln = s.best if s.best else (None, None)
        out.append(Proposal("EQUIPMENT", label, value, "TEXT_RULES", round(conf, 3), eid,
                            doc_id=ev.doc_id if ev else None, evidence_text=ev_txt,
                            evidence_page_id=ln.page_id if ln else None, evidence_bbox=ln.bbox if ln else None))
        if label == "EQUIPMENT_CLASS" and value in CLASS_FAMILY:
            out.append(Proposal("EQUIPMENT", "FAMILY", CLASS_FAMILY[value], "TEXT_RULES", round(conf, 3), eid,
                                doc_id=ev.doc_id if ev else None, evidence_text=f"clase {value}: {ev_txt}",
                                evidence_page_id=ln.page_id if ln else None, evidence_bbox=ln.bbox if ln else None))

    # Sistema de unidades: cotas en mm con bridas ASME (tamaños en pulgadas) es lo habitual (MIXED)
    units = Counter(ln.unit for ev in text_evs for ln in ev.lines if ln.unit in ("mm", '"', "ft-in"))
    n_mm, n_in = units["mm"], units['"'] + units["ft-in"]
    asme = "ASME_B16_5" in scores.get("FLANGE_STANDARD", {})
    if n_mm + n_in >= 5 or (n_mm and asme):
        if n_mm and (n_in >= 3 or asme):
            value, conf = "MIXED", 0.80
            why = f"{n_mm} cotas en mm y {n_in} en pulgadas" + (" · bridas ASME B16.5 (NPS en pulgadas)" if asme else "")
        elif n_mm >= n_in:
            value, conf, why = "METRIC", 0.75, f"{n_mm} cotas en mm y {n_in} en pulgadas"
        else:
            value, conf, why = "IMPERIAL", 0.75, f"{n_mm} cotas en mm y {n_in} en pulgadas o pies"
        out.append(Proposal("EQUIPMENT", "UNIT_SYSTEM", value, "TEXT_RULES", conf, eid, evidence_text=why))
    return out


# ---------------------------------------------------------------- reglas de documento

def rules_document(ev: DocEvidence, tag: str | None) -> list[Proposal]:
    d = ev.doc
    eid = equipment_id_for(tag) if tag else None
    out: list[Proposal] = []
    hint = d.get("doc_type_hint") or "OTHER"
    std = d.get("naming_pattern") == "STANDARD"
    out.append(Proposal("DOCUMENT", "DOC_TYPE", hint, "FILENAME", 0.90 if std else 0.60, eid, doc_id=ev.doc_id,
                        evidence_text=d.get("file_name")))
    if d.get("file_ext") != "pdf":
        return out

    # Tipo por el contenido: hojas de datos (letra pequeña, «DATASHEET») frente a planos
    text = " ".join(norm(ln.text) for ln in ev.all_lines()[:4000])
    page_types = Counter(p.get("page_type") or "" for p in ev.pages)
    ds_words = len(re.findall(W + r"(DATA ?SHEET|HOJA DE DATOS|MECHANICAL DATA|DATOS MECANICOS|SPECIFICATION SHEET)" + E,
                              text))
    or_words = len(re.findall(W + r"(ORIENTATION|ORIENTACION)" + E, text))
    st_words = len(re.findall(W + r"(STRUCTURE|ESTRUCTURA|PLATFORM|PLATAFORMA|LADDER|ESCALERA)" + E, text))
    ds_pages = sum(n for t, n in page_types.items() if t.startswith("DS_"))
    ga_pages = sum(n for t, n in page_types.items() if t.startswith("GA_"))
    content = None
    if ds_pages > ga_pages and (ds_words or ds_pages >= 2):
        content = ("DATASHEET", min(0.9, 0.6 + 0.1 * ds_words + 0.05 * ds_pages), f"{ds_pages} páginas de hoja de datos")
    elif page_types.get("ORIENTATION_SHEET") or (or_words >= 2 and hint == "ORIENTATION"):
        content = ("ORIENTATION", 0.75, f"«ORIENTATION» {or_words} veces")
    elif page_types.get("STRUCTURE_SHEET") or (st_words >= 3 and hint == "STRUCTURE"):
        content = ("STRUCTURE", 0.70, f"«STRUCTURE/PLATFORM» {st_words} veces")
    elif ga_pages and ga_pages >= ds_pages:
        content = ("GA", min(0.85, 0.6 + 0.05 * ga_pages), f"{ga_pages} páginas de plano de disposición")
    if content:
        out.append(Proposal("DOCUMENT", "DOC_TYPE", content[0], "TEXT_RULES", content[1], eid, doc_id=ev.doc_id,
                            evidence_text=content[2]))

    # TAG: ¿aparece en el plano tal cual, parecido (MISMATCH) o no aparece?
    if tag:
        out.append(_tag_proposal(ev, tag, eid))

    # Idiomas y formato de número: ya los mide el preprocesado; quedan registrados como propuestas aplicadas
    if d.get("languages"):
        out.append(Proposal("DOCUMENT", "LANGUAGES", ",".join(d["languages"]), "TEXT_RULES", 0.80, eid,
                            doc_id=ev.doc_id, evidence_text="diccionarios de palabras del preprocesado"))
    if d.get("number_format"):
        out.append(Proposal("DOCUMENT", "NUMBER_FORMAT", d["number_format"], "TEXT_RULES", 0.80, eid,
                            doc_id=ev.doc_id, evidence_text="separadores decimales del preprocesado"))

    # Plantilla
    out.append(Proposal("DOCUMENT", "LAYOUT_FAMILY", layout_family(ev, content[0] if content else hint), "TEXT_RULES",
                        0.60, eid, doc_id=ev.doc_id, evidence_text="páginas, idiomas y cabeceras"))
    return out


def layout_family(ev: DocEvidence, doc_type: str) -> str:
    langs = set(ev.doc.get("languages") or [])
    n = len(ev.pages) or ev.doc.get("page_count") or 0
    text = " ".join(norm(ln.text) for ln in ev.all_lines()[:3000])
    if doc_type == "GA":
        if n > 1:
            return "GA_MULTI_SHEET"
        return "GA_BILINGUAL_SINGLE_SHEET" if len(langs) >= 2 else "GA_SINGLE_SHEET"
    if doc_type == "DATASHEET":
        if re.search(W + r"API[ -]?650" + E, text):
            return "DS_API650_FORM"
        return "DS_MULTI_PAGE" if n > 2 else "DS_SHORT"
    if doc_type == "ORIENTATION":
        return "ORIENTATION_SHEET"
    if doc_type == "STRUCTURE":
        return "STRUCTURE_SHEET"
    return "UNKNOWN"


def _tag_like(k: str, t: str) -> bool:
    """¿Es k un TAG parecido a t pero distinto? (T60T02 frente a 62T02: misma terminación, casi la misma longitud)."""
    if k == t or abs(len(k) - len(t)) > 1 or len(k) < 4 or not (re.search(r"[A-Z]", k) and re.search(r"\d", k)):
        return False
    return SequenceMatcher(None, k, t).ratio() >= 0.7 and k[-3:] == t[-3:]


def _tag_proposal(ev: DocEvidence, tag: str, eid: str) -> Proposal:
    """CONTENT si el TAG del nombre aparece en el plano, MISMATCH si aparece uno parecido y distinto, FILENAME si no
    aparece (lo normal: el cajetín está anonimizado)."""
    t = re.sub(r"[^A-Z0-9]", "", tag.upper())
    exact, similar = None, None
    for ln in ev.all_lines():
        n = norm(ln.text)
        toks = re.findall(r"[A-Z0-9][A-Z0-9 -]{2,14}[A-Z0-9]", n) + re.findall(r"[A-Z0-9][A-Z0-9-]{2,14}[A-Z0-9]", n)
        for tok in toks:
            k = re.sub(r"[^A-Z0-9]", "", tok)
            if k == t and exact is None:
                exact = ln
            elif similar is None and _tag_like(k, t):
                similar = (ln, tok.strip())
    if exact is not None:
        extra = f"; también aparece «{similar[1]}»" if similar else ""
        return Proposal("DOCUMENT", "TAG", tag, "TEXT_RULES", 0.95, eid, doc_id=ev.doc_id,
                        evidence_text=f"CONTENT: el TAG aparece en el plano («{exact.text.strip()[:80]}»){extra}",
                        evidence_page_id=exact.page_id, evidence_bbox=exact.bbox)
    if similar is not None:
        ln, tok = similar
        return Proposal("DOCUMENT", "TAG", tok, "TEXT_RULES", 0.60, eid, doc_id=ev.doc_id,
                        evidence_text=f"MISMATCH: el plano dice «{tok}» y el nombre {tag}",
                        evidence_page_id=ln.page_id, evidence_bbox=ln.bbox)
    return Proposal("DOCUMENT", "TAG", tag, "FILENAME", 0.80, eid, doc_id=ev.doc_id,
                    evidence_text="FILENAME: el TAG no aparece en el plano (cajetín anonimizado)")


def tag_source_of(props: list[Proposal]) -> str:
    for p in props:
        if p.label == "TAG" and p.evidence_text:
            return p.evidence_text.split(":", 1)[0]
    return "FILENAME"

"""Clasificación con Claude (opcional): resumen de la evidencia, miniatura del GA y verificación de citas."""

from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path

from ..nombres import equipment_id_for
from .modelo import (
    DIGEST_MAX_CHARS,
    LLM_CONF_CAP,
    LLM_PROMPT_VERSION,
    LLM_UNVERIFIED_CAP,
    THUMB_MAX_PX,
    VOCAB,
    DocEvidence,
    Proposal,
    norm,
)
from .reglas import E, W, _doc_priority

# ---------------------------------------------------------------- LLM (Claude, solo si se pide)

LLM_SYSTEM = """Eres un ingeniero mecánico que clasifica equipos estáticos y rotativos de planta a partir de sus planos \
(GA: plano de disposición general; HDM: hoja de datos mecánicos; VESOR: orientación de boquillas; ESTRUCTURA).
Recibes un resumen de la evidencia extraída de los PDF (títulos de zonas, cabeceras y celdas de tablas, líneas con \
palabras relevantes) y, si la hay, la vista general del GA.
Reglas:
- Usa solo esa evidencia. Si no basta para una etiqueta, responde UNKNOWN con confianza baja.
- En «evidence» copia literalmente el texto del resumen que lo justifica (una frase corta, tal cual aparece). Si lo \
deduces de la imagen, escribe «VISUAL: » y lo que ves (por ejemplo «VISUAL: faldón cilíndrico bajo el fondo inferior»).
- Clases: COLUMN = columna/torre de proceso (platos o relleno, muy esbelta); VERTICAL_VESSEL = recipiente vertical \
sin platos; HORIZONTAL_VESSEL = recipiente horizontal sobre sillas; TANK = tanque de almacenamiento de fondo plano \
(API 650, techo); PUMP, COMPRESSOR, TURBINE = máquinas.
- Soporte: SKIRT (faldón), LEGS (patas), SADDLES (sillas), FLAT_BOTTOM_ANCHORED (tanque apoyado y anclado), \
BASEPLATE_SKID (bancada).
- UNIT_SYSTEM: MIXED si las cotas van en mm y las boquillas en pulgadas.
- drawn_axis es cómo está dibujado el eje del equipo en el GA. Ojo: hay columnas verticales dibujadas tumbadas en \
hoja apaisada; la clase y el soporte salen del texto (platos, faldón, sillas…), no de cómo está dibujado.
- La confianza es tu probabilidad real de acertar, de 0 a 1."""


LLM_KEYS = {"family": "FAMILY", "equipment_class": "EQUIPMENT_CLASS", "support_type": "SUPPORT_TYPE",
            "unit_system": "UNIT_SYSTEM", "design_code": "DESIGN_CODE", "flange_standard": "FLANGE_STANDARD",
            "drawn_axis": "DRAWN_AXIS"}


def _tool_properties() -> dict:
    """Esquema plano (family, family_confidence, family_evidence…): Haiku lo cumple mejor que objetos anidados."""
    props = {}
    for key, label in LLM_KEYS.items():
        props[key] = {"type": "string", "enum": VOCAB[label]}
        props[f"{key}_confidence"] = {"type": "number", "description": "probabilidad de acertar, de 0 a 1"}
        props[f"{key}_evidence"] = {"type": "string", "description": "cita literal del resumen o «VISUAL: …»"}
    return props


LLM_TOOL = {
    "name": "classify_equipment",
    "description": "Registra las etiquetas del equipo, cada una con su confianza y la evidencia citada.",
    "input_schema": {"type": "object", "properties": _tool_properties(), "required": list(_tool_properties()),
                     "additionalProperties": False},
    "strict": True,
}
MODELS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5"}


def llm_item(data: dict, key: str) -> dict:
    """Lee una etiqueta de la respuesta, plana o anidada ({value, confidence, evidence})."""
    v = data.get(key)
    if isinstance(v, dict):
        return {"value": v.get("value"), "confidence": v.get("confidence"), "evidence": v.get("evidence")}
    if isinstance(v, str) and v.strip().startswith("{"):
        try:
            return llm_item({key: json.loads(v)}, key)
        except ValueError:
            pass
    return {"value": v, "confidence": data.get(f"{key}_confidence"), "evidence": data.get(f"{key}_evidence")}


LLM_FIELDS = {k: v for k, v in LLM_KEYS.items() if v != "DRAWN_AXIS"}

DIGEST_WORDS = re.compile(
    W + r"(SKIRT|FALDON|LEGS?|PATAS?|SADDLES?|SILLAS?|TRAYS?|PLATOS?|PACKING|RELLENO|COLUMN|COLUMNA|TOWER|TORRE|"
    r"TANK|TANQUE|ROOF|TECHO|VESSEL|RECIPIENTE|DRUM|DEPOSITO|HORIZONTAL|VERTICAL|API|ASME|EN ?13445|AD ?2000|"
    r"PD ?5500|CODE|CODIGO|NORMA|DESIGN|DISENO|FLANGE|BRIDA|RATING|CLASS|PN ?\d|ANCHOR|ANCLAJE|BASEPLATE|BANCADA|"
    r"PUMP|BOMBA|COMPRESSOR|COMPRESOR|SERVICE|SERVICIO|TYPE|TIPO|ORIENTATION|SUPPORT|SOPORTE)" + E)


def build_digest(tag: str, evs: list[DocEvidence]) -> str:
    """Resumen compacto de la evidencia de un equipo, el mismo texto contra el que se verifican las citas."""
    parts = [f"EQUIPO {tag}", "Documentos:"]
    for ev in sorted(evs, key=lambda e: (_doc_priority(e), e.doc.get("file_name") or "")):
        d = ev.doc
        parts.append(f"- {d.get('file_name')} · tipo según nombre {d.get('doc_type_hint')} · {len(ev.pages) or d.get('page_count') or '?'} pág"
                     + (f" · texto {d.get('text_quality')}" if d.get("text_quality") else ""))
    for ev in sorted(evs, key=_doc_priority):
        if ev.doc.get("file_ext") != "pdf":
            continue
        sec = [f"\n== {ev.doc.get('file_name')} =="]
        titles = []
        for r in ev.regions:
            t = (r.get("title_text") or "").strip()
            if t and t not in titles:
                titles.append(t)
        if titles:
            sec.append("Títulos de zonas: " + " | ".join(titles[:30]))
        for t in ev.tables[:12]:
            hdr = [h for h in (t.get("header") or []) if h][:10]
            sec.append(f"Tabla {t.get('table_kind_guess') or 'UNKNOWN'}: " + " | ".join(hdr))
            if (t.get("table_kind_guess") or "") in ("DESIGN_DATA", "PROCESS_DATA", "MATERIALS", "UNKNOWN", "WEIGHTS"):
                for row in (t.get("cells") or [])[:14]:
                    cells = [c for c in row if c]
                    if cells:
                        sec.append("   " + " | ".join(cells)[:200])
        seen = set()
        kw = []
        for ln in ev.lines:
            s = ln.text.strip()
            if len(s) >= 3 and s not in seen and DIGEST_WORDS.search(norm(s)):
                seen.add(s)
                kw.append(s[:160])
        if kw:
            sec.append("Líneas con palabras relevantes: " + " | ".join(kw[:70]))
        parts.append("\n".join(sec))
    out = "\n".join(parts)
    return out[:DIGEST_MAX_CHARS]


def _verify(evidence: str, digest_norm: str, has_image: bool) -> bool:
    e = norm(evidence)
    if not e:
        return False
    if e.startswith("VISUAL:"):
        return has_image
    if e in digest_norm:
        return True
    toks = [t for t in re.findall(r"[A-Z0-9][A-Z0-9.#\"/-]*", e) if len(t) >= 2]
    return bool(toks) and sum(t in digest_norm for t in toks) / len(toks) >= 0.7


def _locate(evidence: str, evs: list[DocEvidence]) -> tuple[str | None, str | None, tuple | None]:
    e = norm(evidence)
    if not e or e.startswith("VISUAL:"):
        return None, None, None
    for ev in sorted(evs, key=_doc_priority):
        for ln in ev.all_lines():
            n = norm(ln.text)
            if len(n) >= 3 and (n in e or e in n):
                return ev.doc_id, ln.page_id, ln.bbox
    return None, None, None


class LlmClassifier:
    """Claude por la API de Anthropic (credenciales del SDK: ANTHROPIC_API_KEY o un perfil de `ant auth login`).

    No se puede forzar la herramienta (Sonnet 5.5 rechaza tool_choice forzado): va con tool_choice auto, la
    herramienta en modo estricto y la instrucción explícita de usarla. Si no la usa, classify() falla y el equipo
    se decide solo con reglas."""

    def __init__(self, model_key: str | None = None, client=None):
        key = (model_key or os.environ.get("VELLUM_LLM_MODEL", "haiku")).lower()
        self.endpoint = os.environ.get(f"VELLUM_LLM_{key.upper()}") or MODELS.get(key) or key
        self.model_name = self.endpoint
        self._fixed_client = client            # para tests: objeto con messages.create
        self._sdk = None

    def _client(self):
        if self._fixed_client is not None:
            return self._fixed_client
        if self._sdk is None:
            import anthropic
            self._sdk = anthropic.Anthropic(max_retries=3, timeout=120)
        return self._sdk

    def classify(self, tag: str, evs: list[DocEvidence], images: list[bytes]) -> tuple[list[Proposal], dict, str]:
        digest = build_digest(tag, evs)
        content = []
        for png in images:
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                        "data": base64.b64encode(png).decode()}})
        content.append({"type": "text", "text": digest + "\n\nClasifica el equipo con la herramienta classify_equipment."})
        # max_tokens holgado: el razonamiento adaptativo (activo por defecto en estos modelos) cuenta dentro del tope
        r = self._client().messages.create(
            model=self.endpoint, max_tokens=4096, system=LLM_SYSTEM, tools=[LLM_TOOL],
            tool_choice={"type": "auto"},
            messages=[{"role": "user", "content": content}])
        block = next((b for b in r.content if getattr(b, "type", "") == "tool_use"), None)
        if block is None:
            raise RuntimeError(f"el modelo no devolvió etiquetas (stop_reason={r.stop_reason})")
        return self.to_proposals(tag, evs, block.input, digest, bool(images)), block.input, digest

    def to_proposals(self, tag: str, evs: list[DocEvidence], data: dict, digest: str,
                     has_image: bool) -> list[Proposal]:
        eid = equipment_id_for(tag)
        dnorm = norm(digest)
        out = []
        for key, label in LLM_FIELDS.items():
            item = llm_item(data, key)
            value = item.get("value")
            if value not in VOCAB[label] or value == "UNKNOWN":
                continue
            try:
                conf = min(LLM_CONF_CAP, float(item.get("confidence") or 0.5))
            except (TypeError, ValueError):
                conf = 0.5
            ev_text = (item.get("evidence") or "").strip()
            if not _verify(ev_text, dnorm, has_image):
                conf = min(conf, LLM_UNVERIFIED_CAP)
                ev_text = "[cita no encontrada en la evidencia] " + ev_text
            doc_id, page_id, bbox = _locate(item.get("evidence") or "", evs)
            out.append(Proposal("EQUIPMENT", label, value, "LLM", conf, eid, doc_id=doc_id, evidence_text=ev_text,
                                evidence_page_id=page_id, evidence_bbox=bbox, classifier_version=LLM_PROMPT_VERSION,
                                model=self.model_name))
        return out

    def drawn_axis(self, data: dict) -> tuple[str, float] | None:
        item = llm_item(data, "drawn_axis")
        if item.get("value") in ("AXIS_VERTICAL", "AXIS_HORIZONTAL"):
            try:
                return item["value"], min(LLM_CONF_CAP, float(item.get("confidence") or 0.5))
            except (TypeError, ValueError):
                return item["value"], 0.5
        return None


def thumbnail(png_path: Path) -> bytes:
    """Vista general reducida a ≤ THUMB_MAX_PX de lado para el LLM."""
    import pymupdf
    pix = pymupdf.Pixmap(str(png_path))
    while max(pix.width, pix.height) > THUMB_MAX_PX:
        pix.shrink(1)
    return pix.tobytes("png")


def pick_thumbnail_page(evs: list[DocEvidence]) -> dict | None:
    """Primera página con vistas del GA vigente (o del último GA)."""
    gas = [ev for ev in evs if ev.doc_type == "GA" and ev.pages]
    if not gas:
        return None
    gas.sort(key=lambda e: (bool(e.doc.get("is_latest")), e.doc.get("rev") or 0), reverse=True)
    pages = sorted(gas[0].pages, key=lambda p: p.get("page_no") or 0)
    for p in pages:
        if (p.get("page_type") or "") in ("GA_FULL_SHEET", "GA_VIEWS_SHEET") and p.get("overview_path"):
            return p
    return next((p for p in pages if p.get("overview_path")), None)

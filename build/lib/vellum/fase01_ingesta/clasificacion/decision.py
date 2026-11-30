"""Decisión por etiqueta, perfil de procesado, revisión humana y clasificación de un equipo."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone

from ..nombres import equipment_id_for
from .llm import LlmClassifier, llm_item, pick_thumbnail_page
from .modelo import (
    AGREE_LABELS,
    AUTO_OK_MIN,
    CLASS_FAMILY,
    DISSENT_MIN,
    EQUIPMENT_COLUMN,
    EQUIPMENT_LABELS,
    HUMAN_STATUSES,
    LLM_PROMPT_VERSION,
    PROFILE_LABELS,
    VOCAB,
    DocEvidence,
    Proposal,
)
from .reglas import rules_document, rules_equipment, tag_source_of

# ---------------------------------------------------------------- decisión

@dataclass
class LabelDecision:
    value: str
    confidence: float
    agree: bool
    applied: list[Proposal]
    dissent: list[Proposal]


def decide_label(props: list[Proposal]) -> LabelDecision | None:
    if not props:
        return None
    human = [p for p in props if p.source == "HUMAN"]
    if human:
        p = human[-1]
        return LabelDecision(p.value, 1.0, True, [p], [])
    groups: dict[str, list[Proposal]] = defaultdict(list)
    for p in props:
        if p.value and p.value != "UNKNOWN":
            groups[p.value].append(p)
    if not groups:
        return LabelDecision("UNKNOWN", 0.0, True, [], [])

    def score(ps: list[Proposal]) -> float:
        best: dict[str, float] = {}
        for p in ps:                         # una fuente cuenta una vez: su propuesta más fuerte
            best[p.source] = max(best.get(p.source, 0.0), p.confidence)
        prod = 1.0
        for c in best.values():
            prod *= 1 - c
        return 1 - prod

    ranked = sorted(groups.items(), key=lambda kv: score(kv[1]), reverse=True)
    win_value, win = ranked[0]
    runner = score(ranked[1][1]) if len(ranked) > 1 else 0.0
    conf = max(0.0, score(win) - 0.5 * runner)
    dissent = [p for v, ps in ranked[1:] for p in ps if p.confidence >= DISSENT_MIN]
    return LabelDecision(win_value, round(conf, 3), not dissent, win, dissent)


def pick_profile(family: str, eq_class: str, profiles: list[dict]) -> tuple[dict | None, bool]:
    active = [p for p in profiles if p.get("active")]
    for p in active:
        if not p.get("is_fallback") and p.get("match_family") == family and eq_class in (p.get("match_classes") or []):
            return p, False
    fb = next((p for p in active if p.get("is_fallback")), None)
    return fb, True


@dataclass
class TagResult:
    tag: str
    equipment: dict
    proposals: list[Proposal]
    doc_updates: list[dict]
    decisions: dict[str, LabelDecision]
    notes: list[str] = field(default_factory=list)
    changed: bool = True


def decide_equipment(tag: str, proposals: list[Proposal], profiles: list[dict], previous: dict | None,
                     now: datetime, llm_ok: bool) -> TagResult:
    eid = equipment_id_for(tag)
    notes: list[str] = []
    eq_props = [p for p in proposals if p.scope == "EQUIPMENT"]
    decisions: dict[str, LabelDecision] = {}
    for label in EQUIPMENT_LABELS:
        d = decide_label([p for p in eq_props if p.label == label])
        if d:
            decisions[label] = d
    family = decisions["FAMILY"].value if "FAMILY" in decisions else "UNKNOWN"
    eq_class = decisions["EQUIPMENT_CLASS"].value if "EQUIPMENT_CLASS" in decisions else "UNKNOWN"
    consistent = eq_class not in CLASS_FAMILY or CLASS_FAMILY[eq_class] == family
    if not consistent:
        notes.append(f"la clase {eq_class} no es de la familia {family}")
    profile, fallback = pick_profile(family, eq_class, profiles)
    if fallback:
        notes.append(f"perfil de reserva: ningún perfil activo admite {family} · {eq_class}")
    labels_conf = min((decisions[k].confidence if k in decisions else 0.0) for k in PROFILE_LABELS)
    agree = consistent and all(decisions[k].agree for k in AGREE_LABELS if k in decisions)
    for k in AGREE_LABELS:
        if k in decisions and not decisions[k].agree:
            alt = ", ".join(sorted({f"{p.value} ({p.source} {p.confidence:.2f})" for p in decisions[k].dissent}))
            notes.append(f"{k}: {decisions[k].value} frente a {alt}")
    if not llm_ok:
        notes.append("sin propuesta del LLM: decide solo con reglas")
    status = "AUTO_OK" if (agree and labels_conf >= AUTO_OK_MIN and not fallback) else "NEEDS_REVIEW"
    if status == "NEEDS_REVIEW" and labels_conf < AUTO_OK_MIN:
        notes.append(f"confianza de familia y clase {labels_conf:.2f} < {AUTO_OK_MIN}")

    labels = {EQUIPMENT_COLUMN[k]: (decisions[k].value if k in decisions else "UNKNOWN") for k in EQUIPMENT_LABELS}
    labels["profile_id"] = profile["profile_id"] if profile else None
    if previous and previous.get("classification_status") in HUMAN_STATUSES:
        # Lo confirmado por una persona no lo cambia una reclasificación automática: las propuestas quedan como
        # historial (sin aplicar) y se avisa si ahora discrepan.
        diffs = [f"{c}: {previous.get(c)} → {v}" for c, v in labels.items() if previous.get(c) != v]
        if diffs:
            notes.append("revisado por una persona; las fuentes proponen ahora otra cosa (" + "; ".join(diffs) + ")")
        return TagResult(tag, dict(previous), proposals, [], decisions, notes, changed=False)

    for d in decisions.values():
        for p in d.applied:
            p.is_applied = True
    prev_labels = {c: previous.get(c) for c in labels} if previous else None
    label_version = int(previous.get("label_version") or 1) if previous else 1
    if previous and prev_labels != labels:
        label_version += 1
    changed = (not previous or prev_labels != labels or previous.get("classification_status") != status
               or bool(previous.get("signals_agree")) != agree
               or abs(float(previous.get("labels_confidence") or 0) - labels_conf) > 1e-3)
    eq = {
        "equipment_id": eid, "tag": tag, **labels,
        "labels_confidence": round(labels_conf, 3), "signals_agree": agree, "classification_status": status,
        "label_version": label_version,
        "reroute_reason": previous.get("reroute_reason") if previous else None,
        "classified_by": "system",
        "classified_at": now if (not previous or prev_labels != labels or previous.get("classification_status") != status)
        else previous.get("classified_at"),
        "created_at": (previous or {}).get("created_at") or now,
        "review_reason": " · ".join(notes)[:1000] if status == "NEEDS_REVIEW" else None,
    }
    changed = changed or (previous or {}).get("review_reason") != eq["review_reason"]
    return TagResult(tag, eq, proposals, [], decisions, notes, changed=changed)


def apply_review(previous: dict, sets: dict[str, str], user: str, note: str | None, profiles: list[dict],
                 now: datetime) -> tuple[dict, list[Proposal], list[str]]:
    """Revisión humana: confirma las etiquetas actuales (sin sets) o corrige algunas (LABEL=VALOR).

    Devuelve la fila nueva del equipo, las propuestas HUMAN y las etiquetas corregidas (para desaplicar las propuestas
    anteriores de esas etiquetas)."""
    sets = {k.upper(): v.upper() for k, v in sets.items()}
    for k, v in sets.items():
        if k not in EQUIPMENT_COLUMN:
            raise ValueError(f"etiqueta desconocida {k}; válidas: {', '.join(EQUIPMENT_COLUMN)}")
        if v not in VOCAB[k]:
            raise ValueError(f"{k}={v} no vale; valores: {', '.join(VOCAB[k])}")
    if "EQUIPMENT_CLASS" in sets and "FAMILY" not in sets and sets["EQUIPMENT_CLASS"] in CLASS_FAMILY:
        sets["FAMILY"] = CLASS_FAMILY[sets["EQUIPMENT_CLASS"]]
    labels = {c: previous.get(c) for c in EQUIPMENT_COLUMN.values()}
    changed = [k for k, v in sets.items() if labels[EQUIPMENT_COLUMN[k]] != v]
    for k, v in sets.items():
        labels[EQUIPMENT_COLUMN[k]] = v
    profile, fallback = pick_profile(labels["family"], labels["equipment_class"], profiles)
    why = f"{'corregido' if changed else 'confirmado'} por {user}" + (f": {note}" if note else "")
    eid = previous["equipment_id"]
    props = [Proposal("EQUIPMENT", k, labels[c], "HUMAN", 1.0, eid, evidence_text=why, classifier_version="human-v1",
                      is_applied=True, created_by=user)
             for k, c in EQUIPMENT_COLUMN.items() if k in sets or not changed]
    prev_labels = {c: previous.get(c) for c in list(EQUIPMENT_COLUMN.values()) + ["profile_id"]}
    new_labels = {**labels, "profile_id": profile["profile_id"] if profile else None}
    eq = {**previous, **new_labels,
          "labels_confidence": 1.0,
          "classification_status": "OVERRIDDEN" if changed else "CONFIRMED",
          "label_version": int(previous.get("label_version") or 1) + (1 if prev_labels != new_labels else 0),
          "classified_by": user, "classified_at": now}
    if fallback:
        eq["classification_status"] = "OVERRIDDEN"
    return eq, props, changed


def decide_documents(tag: str, evs: list[DocEvidence], proposals: list[Proposal],
                     drawn_by_doc: dict[str, str]) -> list[dict]:
    eid = equipment_id_for(tag)
    out = []
    for ev in evs:
        dp = [p for p in proposals if p.scope == "DOCUMENT" and p.doc_id == ev.doc_id]
        upd = {"doc_id": ev.doc_id, "equipment_id": eid, "doc_type": None, "doc_type_confidence": None}
        dt = decide_label([p for p in dp if p.label == "DOC_TYPE"])
        if dt:
            upd["doc_type"], upd["doc_type_confidence"] = dt.value, dt.confidence
            for p in dt.applied:
                p.is_applied = True
        lf = [p for p in dp if p.label == "LAYOUT_FAMILY"]
        upd["layout_family"] = lf[0].value if lf else None
        tp = [p for p in dp if p.label == "TAG"]
        upd["tag_source"] = tag_source_of(tp) if tp else ("FILENAME" if ev.doc.get("tag") else None)
        for p in dp:
            if p.label in ("LAYOUT_FAMILY", "LANGUAGES", "NUMBER_FORMAT", "TAG", "DRAWN_AXIS"):
                p.is_applied = True
        upd["drawn_axis"] = drawn_by_doc.get(ev.doc_id) if upd.get("doc_type") == "GA" else None
        out.append(upd)
    return out


def classify_tag(tag: str, evs: list[DocEvidence], profiles: list[dict], previous: dict | None,
                 llm: LlmClassifier | None, image_loader=None, now: datetime | None = None) -> TagResult:
    """Clasifica un equipo. image_loader(page) → bytes PNG de su vista general, o None."""
    now = now or datetime.now(timezone.utc)
    proposals: list[Proposal] = []
    for ev in evs:
        proposals += rules_document(ev, tag)
    proposals += rules_equipment(tag, evs)
    notes: list[str] = []
    drawn_by_doc: dict[str, str] = {}
    llm_ok = False
    if llm is not None:
        images = []
        page = pick_thumbnail_page(evs)
        if page and image_loader:
            try:
                png = image_loader(page)
                if png:
                    images.append(png)
            except Exception as e:  # noqa: BLE001
                notes.append(f"sin miniatura para el LLM ({str(e)[:80]})")
        try:
            llm_props, data, _ = llm.classify(tag, evs, images)
            proposals += llm_props
            llm_ok = True
            drawn = llm.drawn_axis(data)
            if drawn and page and images:
                drawn_by_doc[page["doc_id"]] = drawn[0]
                proposals.append(Proposal("DOCUMENT", "DRAWN_AXIS", drawn[0], "LLM", drawn[1], equipment_id_for(tag),
                                          doc_id=page["doc_id"],
                                          evidence_text=llm_item(data, "drawn_axis").get("evidence"),
                                          evidence_page_id=page.get("page_id"),
                                          classifier_version=LLM_PROMPT_VERSION, model=llm.model_name))
        except Exception as e:  # noqa: BLE001
            notes.append(f"LLM no disponible ({type(e).__name__}: {str(e)[:120]})")
    res = decide_equipment(tag, proposals, profiles, previous, now, llm_ok)
    res.notes = notes + res.notes
    res.doc_updates = decide_documents(tag, evs, proposals, drawn_by_doc)
    return res

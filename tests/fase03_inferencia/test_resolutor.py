"""Resolutor de la fase 03: capa A → capa de inferencia → (juez) → capa B.

Viene de hack-tc03: tests/test_resolve.py. Usa los JSON crudos reales del contrato (VELLUM_DATOS/contratos/reales,
fuera de git): sin ellos esos tests se omiten. La escritura en las tablas (run_extraction sobre el almacén) se
prueba en test_tablas.py con el ejemplo ficticio, que siempre está."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from vellum.core.contrato.capas import all_params, params_index, validate_model
from vellum.core.contrato.capas.compat import to_equipment_model
from vellum.fase03_inferencia.resolutor import resolve
from vellum.fase03_inferencia.juez import Judge, select_cases
from vellum.core.contrato.capas.desglose import extracted_fields_row
from vellum.fase03_inferencia.filas import validated_extraction_row
from vellum.fase03_inferencia.tablas import notes_text

ROOT = Path(__file__).resolve().parents[2]
REALES = Path(os.environ.get("VELLUM_DATOS") or ROOT / "data") / "contratos" / "reales"
CASES = ["KX-C-0001_rev2", "30V07_rev1", "47T05_rev1"]
AS_OF = "2026-11-26T00:00:00Z"


def _real(name: str, capa: str) -> dict:
    f = REALES / f"{name}.{capa}.json"
    if not f.exists():
        pytest.skip(f"sin ejemplos reales en {REALES} (VELLUM_DATOS)")
    return json.loads(f.read_text(encoding="utf-8"))


def _readings(name: str) -> dict:
    return _real(name, "lecturas")


def _ref(name: str) -> dict:
    return _real(name, "modelo")


@pytest.fixture(scope="module")
def resolved() -> dict:
    return {n: resolve(_readings(n), as_of=AS_OF) for n in CASES}


# ------------------------------------------------------------------ contrato y equipos reales
@pytest.mark.parametrize("name", CASES)
def test_real_examples_valid(resolved, name):
    r = resolved[name]
    assert r.errors == [], r.errors[:5]
    assert validate_model(r.model, _readings(name)) == []
    assert len(r.model_sha256) == 64


@pytest.mark.parametrize("name", CASES)
def test_same_components_as_reference(resolved, name):
    ours = {c["id"]: c for c in resolved[name].model["components"]}
    ref = {c["id"]: c for c in _ref(name)["components"]}
    assert set(ours) == set(ref)
    for cid, c in ref.items():
        assert ours[cid]["kind"] == c["kind"], cid
        assert ours[cid].get("mount") == c.get("mount"), cid


# diferencias aceptadas con el JSON de referencia (hecho a mano): donde somos más prudentes, no más listos
ACCEPTED = {("KX-C-0001_rev2", "NOZZLE:B2", "x"), ("KX-C-0001_rev2", "NOZZLE:B2", "y")}


@pytest.mark.parametrize("name", CASES)
def test_values_match_reference(resolved, name):
    ours = {(c, k): p for c, k, p in all_params(resolved[name].model)}
    bad = []
    for c, k, p in all_params(_ref(name)):
        if (name, c, k) in ACCEPTED or (c, k) not in ours or "v" not in p:
            continue
        a, b = p["v"], ours[(c, k)]["v"]
        same = abs(a - b) <= 1.0 if isinstance(a, (int, float)) and not isinstance(a, bool) else a == b
        if not same:
            bad.append((c, k, a, b))
    assert bad == []


def test_deterministic(resolved):
    again = resolve(_readings("30V07_rev1"), as_of=AS_OF)
    assert again.model_sha256 == resolved["30V07_rev1"].model_sha256


@pytest.mark.parametrize("name", CASES)
def test_engine_can_read_it(resolved, name):
    em = to_equipment_model(resolved[name].model, _readings(name))
    assert em.nozzles


# ------------------------------------------------------------------ reglas finas
def test_provisional_hold_value_is_kept_and_flagged(resolved):
    m = resolved["KX-C-0001_rev2"].model
    w = m["attributes"]["weights"]["empty"]
    assert w["v"] == 106818.0 and w["b"] == "READ" and w["drawing_state"] == "HOLD"
    assert any(i["code"] == "HOLD" and i["param"] == "empty" for i in m["issues"])


def test_not_applicable_is_not_predicted(resolved):
    m = resolved["30V07_rev1"].model
    nps = params_index(m)["NOZZLE:K2.nps"]
    assert nps["b"] == "DEFAULT" and nps["v"] == 1.0
    assert any(i["component"] == "NOZZLE:K2" and "no aplica" in i["message"] for i in m["issues"])


def test_data_alert_is_inherited(resolved):
    m = resolved["47T05_rev1"].model
    p = params_index(m)["SHELL:1.thickness"]
    assert p.get("data_alert") is True
    assert any(i["code"] == "DATA_ALERT" and i["component"] == "SHELL:1" for i in m["issues"])


def test_computed_from_readings_is_derived(resolved):
    od = params_index(resolved["KX-C-0001_rev2"].model)["SUPPORT:SKIRT.outer_diameter_top"]
    assert od["b"] == "DERIVED" and od["v"] == 2632.0


def _with_conflict() -> dict:
    """30V07 con una segunda lectura de la elevación de N1, de la hoja de datos, que no coincide."""
    rd = _readings("30V07_rev1")
    src = next(r for r in rd["readings"] if r["entity"] == "NOZZLE" and r["key"] == "N1" and r["field"] == "elevation")
    doc = {"doc_id": "hdm-1", "doc_type": "DATASHEET", "rev": rd["rev"], "data_alert": False}
    rd["documents"].append(doc)
    alt = dict(src, rid="r:30V07-1-900", doc_id="hdm-1", raw="1250", value=1250.0, conf=0.9, ref=None,
               ref_type=None)
    rd["readings"].append(alt)
    return rd


def test_conflict_is_reconciled_with_alternative():
    r = resolve(_with_conflict(), as_of=AS_OF)
    p = params_index(r.model)["NOZZLE:N1.s"]
    assert r.errors == []
    assert p["b"] == "RECONCILED" and p["v"] == 1150.0 and p["alt"][0]["v"] == 1250.0
    assert any(i["code"] == "CONFLICT" and i["component"] == "NOZZLE:N1" for i in r.model["issues"])


# ------------------------------------------------------------------ juez
class _FakeClient:
    def __init__(self, verdicts_fn):
        self.calls = 0
        self.fn = verdicts_fn
        self.messages = self

    def create(self, **kw):
        self.calls += 1
        assert "temperature" not in kw and kw["tool_choice"] == {"type": "auto"}
        text = kw["messages"][0]["content"]
        cases = json.loads(text.split("<datos_del_plano>\n", 1)[1].split("\n</datos_del_plano>", 1)[0])
        block = SimpleNamespace(type="tool_use", input={"verdicts": self.fn(cases)})
        return SimpleNamespace(stop_reason="tool_use", content=[block])


def _judge(tmp_path, fn) -> Judge:
    return Judge(client=_FakeClient(fn), cache_dir=tmp_path, model_key="opus")


def test_judge_selects_only_doubtful_cases():
    r = resolve(_with_conflict(), as_of=AS_OF)
    cases = select_cases(r.model, _with_conflict())
    assert cases and cases[0].kind == "CONFLICT" and cases[0].target == "NOZZLE:N1.s"
    assert len(cases[0].candidates) == 2


def test_judge_can_pick_another_read_candidate(tmp_path):
    def fn(cases):
        return [{"case_id": c["case_id"], "verdict": "DISAGREE" if c["kind"] == "CONFLICT" else "AGREE",
                 "pick_index": 1 if c["kind"] == "CONFLICT" else -1, "reason": "la hoja de datos manda",
                 "citation": "1250"} for c in cases]
    rd = _with_conflict()
    j = _judge(tmp_path, fn)
    r = resolve(rd, as_of=AS_OF, judge=j)
    p = params_index(r.model)["NOZZLE:N1.s"]
    assert r.errors == []
    assert p["v"] == 1250.0 and p["rule"] == "JUDGE.PICK_CANDIDATE@1" and p["alt"][0]["v"] == 1150.0
    v = validated_extraction_row(r, extraction_id="ex-1", equipment_id="eq", created_at=AS_OF,
                                 judge_model=j.model)
    assert v["n_fields_judge"] == 1 and v["model"] == "claude-opus-5-5"
    f = {x["field_path"]: x for x in extracted_fields_row(r.model, rd, json_id="vx", source_table="VALIDATED",
                                                          validated_extraction_id="vx", equipment_id="eq",
                                                          created_at=AS_OF, verdicts=r.judge)["fields"]}
    assert f["NOZZLE:N1.s"]["value_origin"] == "JUDGE" and f["NOZZLE:N1.s"]["judge_verdict"] == "DISAGREE"
    # misma entrada → caché: no vuelve a llamar al modelo y sale el mismo JSON
    r2 = resolve(rd, as_of=AS_OF, judge=j)
    assert j._client.calls == 1 and r2.model_sha256 == r.model_sha256


def test_judge_pick_keeps_data_alert_of_the_alternative(tmp_path):
    """El ganador de antes venía de una lectura con data_alert y el juez elige la otra: el antiguo ganador queda
    en alt y el parámetro sigue heredando data_alert (lo exige el contrato; caso real 47T05 rev 1, K2.theta)."""
    def fn(cases):
        return [{"case_id": c["case_id"], "verdict": "DISAGREE" if c["kind"] == "CONFLICT" else "AGREE",
                 "pick_index": 1 if c["kind"] == "CONFLICT" else -1, "reason": "la hoja de datos manda",
                 "citation": "1250"} for c in cases]
    rd = _with_conflict()
    old = next(r for r in rd["readings"] if r["entity"] == "NOZZLE" and r["key"] == "N1"
               and r["field"] == "elevation" and r["rid"] != "r:30V07-1-900")
    old["data_alert"] = True
    base = params_index(resolve(rd, as_of=AS_OF).model)["NOZZLE:N1.s"]
    assert base["v"] == 1150.0 and base["data_alert"] is True
    r = resolve(rd, as_of=AS_OF, judge=_judge(tmp_path, fn))
    p = params_index(r.model)["NOZZLE:N1.s"]
    assert p["v"] == 1250.0 and p["rule"] == "JUDGE.PICK_CANDIDATE@1" and old["rid"] in p["alt"][0]["src"]
    assert p.get("data_alert") is True
    assert r.errors == []


def test_judge_never_invents_values(tmp_path):
    fn = lambda cases: [{"case_id": c["case_id"], "verdict": "DISAGREE", "pick_index": 7, "reason": "otro",  # noqa: E731
                         "citation": ""} for c in cases]
    r = resolve(_with_conflict(), as_of=AS_OF, judge=_judge(tmp_path, fn))
    p = params_index(r.model)["NOZZLE:N1.s"]
    assert p["v"] == 1150.0 and p["b"] == "RECONCILED"
    assert all(v["verdict"] == "REVIEW" for v in r.judge)


def test_judge_offline_changes_nothing(tmp_path):
    class Boom:
        messages = property(lambda self: (_ for _ in ()).throw(ConnectionError("sin red")))
    base = resolve(_with_conflict(), as_of=AS_OF)
    r = resolve(_with_conflict(), as_of=AS_OF, judge=Judge(client=Boom(), cache_dir=tmp_path))
    assert params_index(r.model)["NOZZLE:N1.s"]["v"] == params_index(base.model)["NOZZLE:N1.s"]["v"]
    assert r.judge and all(not v["evaluated"] for v in r.judge)


# ------------------------------------------------------------------ filas y silver
def test_rows_origin_split(resolved):
    r = resolved["30V07_rev1"]
    v = validated_extraction_row(r, extraction_id="ex-1", equipment_id="eq", created_at=AS_OF)
    f = extracted_fields_row(r.model, _readings("30V07_rev1"), json_id=v["validated_extraction_id"],
                             source_table="VALIDATED", validated_extraction_id=v["validated_extraction_id"],
                             equipment_id="eq", created_at=AS_OF)
    assert f["n_fields"] == v["n_fields"] == len(f["fields"])
    origins = {x["value_origin"] for x in f["fields"]}
    assert origins <= {"EXTRACTOR", "INFERENCE", "JUDGE", "ENGINEER"} and {"EXTRACTOR", "INFERENCE"} <= origins
    assert v["n_fields_rules"] == sum(x["value_origin"] == "INFERENCE" for x in f["fields"])
    inferred = [x for x in f["fields"] if x["basis"] == "INFERRED"]
    assert inferred and all(x["grade"] in ("C", "D") and x["rule_id"] and x["raw_text"] is None for x in inferred)
    assert f["json_sha256"] == v["json_sha256"] == r.model_sha256


def test_notes_text_reading_order():
    regions = [{"region_id": "R1", "doc_id": "d", "region_type": "NOTES", "bbox_pt": {"y0": 10}}]
    sp = lambda i, x, y, t, **kw: {"span_id": i, "region_id": "R1", "text": t,  # noqa: E731
                                   "bbox_pt": {"x0": x, "y0": y, "x1": x + 10, "y1": y + 5}, "font_size": 6, **kw}
    spans = [sp("b", 50, 20, "SOLDADURAS"), sp("a", 10, 20, "1. TODAS LAS"), sp("c", 10, 30, "2. CA 3 mm"),
             sp("x", 10, 40, "fantasma", is_visible=False)]
    [(doc, text, ocr)] = notes_text(regions, spans)
    assert text == "1. TODAS LAS SOLDADURAS\n2. CA 3 mm" and doc == "d" and not ocr


def test_field_keys_match_migrations():
    """Lo que escribe el resolutor en extracted_fields.fields son exactamente las claves que documenta la migración."""
    import re

    from vellum.core.contrato.capas.desglose import FIELD_KEYS
    sql = next((ROOT / "supabase" / "migrations").glob("*_tablas.sql")).read_text(encoding="utf-8")
    doc = sql.split("comment on column public.extracted_fields.fields is $c$")[1].split("$c$")[0]
    doc = doc.split("Claves de cada elemento:", 1)[1]
    while re.search(r"\([^()]*\)", doc):                 # fuera las explicaciones entre paréntesis
        doc = re.sub(r"\([^()]*\)", "", doc)
    keys = [m.group(1) for m in (re.match(r"\s*([a-z_]+)", x) for x in doc.split("·")) if m]
    assert sorted(FIELD_KEYS) == sorted(set(keys))


# ------------------------------------------------------------------ humano en el bucle
from vellum.fase03_inferencia.resolutor import reglas_proyecto as PR  # noqa: E402
from vellum.fase03_inferencia.resolutor.preguntas import apply_answers, triage  # noqa: E402


def test_questions_are_few_and_ranked():
    r = resolve(_with_conflict(), as_of=AS_OF)
    eng = [q for q in r.questions if q["audience"] == "ENGINEER"]
    assert 0 < len(eng) <= 3 and r.review_status == "NEEDS_REVIEW"
    assert eng == sorted(eng, key=lambda q: -q["priority"])
    conflict = next(q for q in eng if q["kind"] == "CONFLICT")
    assert conflict["field_paths"] == ["NOZZLE:N1.s"]
    vals = [o["value_num"] for o in conflict["options"] if o["value_num"] is not None]
    assert vals == [1150.0, 1250.0] and conflict["options"][1]["source_doc_id"] == "hdm-1"


def test_hold_goes_to_client_as_one_tq(resolved):
    qs = resolved["KX-C-0001_rev2"].questions
    tq = [q for q in qs if q["audience"] == "CLIENT"]
    assert len(tq) == 1 and len(tq[0]["field_paths"]) == 3 and tq[0]["kind"] == "PROVISIONAL"


def test_nothing_to_ask_is_auto_approved():
    assert triage([]) == "AUTO_APPROVED"


def test_answer_recalculates_dependents():
    rd = _readings("30V07_rev1")
    base = resolve(rd, as_of=AS_OF).model
    new, row = apply_answers(rd, base, [{"field_path": "SHELL:1.inner_diameter", "value": 2000.0}],
                             modification_id="mod-1", validated_extraction_id="vx-1", equipment_id="eq",
                             modified_by="ing@empresa", modified_at=AS_OF)
    idx = params_index(new)
    assert idx["SHELL:1.inner_diameter"]["b"] == "HUMAN" and idx["SHELL:1.inner_diameter"]["v"] == 2000.0
    assert idx["SHELL:1.inner_diameter"]["src"][0].startswith("chg:")
    assert idx["HEAD:START.inner_diameter"]["v"] == 2000.0  # depende del tramo: se recalcula solo
    assert {"SHELL:1.inner_diameter", "HEAD:START.inner_diameter", "HEAD:START.depth"} <= set(row["changed_fields"])
    assert row["n_changes"] == len(row["changes"]) and row["json_sha256"] and validate_model(new, rd) == []
    assert {"field_path", "entity_key", "field_name", "change_type", "value_before", "value_after",
            "unit"} == set(row["changes"][0])


def _answers(value, n, param=("NOZZLE", "facing")):
    return [{"question_id": f"q{i}", "equipment_id": f"eq{i}", "equipment_class": "HORIZONTAL_VESSEL",
             "param": param, "answer_value": value, "answer_scope": "PROJECT", "question_text": "cara"}
            for i in range(n)]


def _approved_with(facing: str, n: int) -> list[dict]:
    m = resolve(_readings("30V07_rev1"), as_of=AS_OF).model
    out = []
    for i in range(n):
        x = copy.deepcopy(m)
        x["equipment"]["tag"] = f"EQ{i}"
        for c in x["components"]:
            if c["type"] == "NOZZLE":
                c["params"]["facing"] = {"v": facing, "b": "READ", "src": ["r:x"]}
        out.append(x)
    return out


def test_project_rule_guardrails():
    rules, rej = PR.propose(_answers("FF", 2), project_id="P1", proposed_by="ana", now=AS_OF)
    assert not rules and "hacen falta 3" in rej[0]["reason"]
    rules, rej = PR.propose(_answers("FF", 2) + _answers("RF", 1), project_id="P1", proposed_by="ana", now=AS_OF)
    assert not rules and "no coinciden" in rej[0]["reason"]
    rules, rej = PR.propose(_answers(5000, 3, ("NOZZLE", "s")), project_id="P1", proposed_by="ana", now=AS_OF)
    assert not rules and "medida de la pieza" in rej[0]["reason"]
    [rule], _ = PR.propose(_answers("FF", 3), project_id="P1", proposed_by="ana", now=AS_OF)
    assert rule["status"] == "PROPOSED" and rule["scope"] == "project" and rule["evidence_count"] == 3
    with pytest.raises(PR.GuardrailError, match="otra persona"):
        PR.approve(rule, approver="ana", approved_models=_approved_with("FF", 3), now=AS_OF)
    with pytest.raises(PR.GuardrailError, match="backtest"):
        PR.approve(rule, approver="luis", approved_models=_approved_with("RF", 3), now=AS_OF)
    ok = PR.approve(rule, approver="luis", approved_models=_approved_with("FF", 3), now=AS_OF)
    assert ok["status"] == "APPROVED" and ok["backtest_accuracy"] == 1.0
    # solo rellena lo que el plano no dice; lo leído gana; solo en su proyecto
    rd = _readings("30V07_rev1")
    for r_ in rd["readings"]:
        if r_["entity"] == "NOZZLE" and r_["key"] == "N2" and r_["field"] == "facing":
            r_["state"], r_["value"], r_["text"] = "NOT_OBSERVED", None, None
    r = resolve(rd, as_of=AS_OF, project_rules=[ok], project_id="P1")
    idx = params_index(r.model)
    assert r.errors == []
    assert idx["NOZZLE:N2.facing"]["v"] == "FF" and idx["NOZZLE:N2.facing"]["grade"] == "C"
    assert idx["NOZZLE:N1.facing"]["v"] == "RF" and idx["NOZZLE:N1.facing"]["b"] == "READ"
    f = {x["field_path"]: x for x in extracted_fields_row(r.model, rd, json_id="vx", source_table="VALIDATED",
                                                           validated_extraction_id="vx", equipment_id="eq",
                                                           created_at=AS_OF)["fields"]}
    assert f["NOZZLE:N2.facing"]["value_origin"] == "INFERENCE"
    other = resolve(rd, as_of=AS_OF, project_rules=[ok], project_id="OTRO")
    assert params_index(other.model)["NOZZLE:N2.facing"]["v"] == "RF"
    # se suspende sola si los planos la contradicen
    sus = PR.check_contamination(ok, _approved_with("RF", 2), now=AS_OF)
    assert sus["status"] == "SUSPENDED" and "contradicen" in sus["suspended_reason"]
    assert PR.active_defaults([sus], project_id="P1", equipment_class="HORIZONTAL_VESSEL") == {}


def test_judge_va_por_core_ia(monkeypatch):
    """El juez usa el proveedor de vellum.core.ia: sin clave de Anthropic, el AI Gateway de Vercel con sus IDs."""
    pytest.importorskip("anthropic")
    from vellum.core import ia
    monkeypatch.setenv("VERCEL_AI_GATEWAY", "vck_prueba")
    j = Judge()
    assert j.model_id == "anthropic/claude-opus-5.5" and j.provider == "AI Gateway de Vercel"
    c = j.client()
    assert str(c.base_url).rstrip("/") == ia.GATEWAY_URL and c.api_key == "vck_prueba"


def test_judge_solo_haiku(monkeypatch):
    monkeypatch.setenv("VERCEL_AI_GATEWAY", "vck_prueba")
    monkeypatch.setenv("VELLUM_LLM_OPUS", "haiku")
    assert Judge().model_id == "anthropic/claude-haiku-5.5"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-prueba")
    assert Judge(model_key="sonnet").model_id == "claude-sonnet-5-5"


# ------------------------------------------------------------------ triaje: la forma del equipo se pregunta siempre
def test_shape_without_drawing_support_is_asked_first(resolved):
    """Un diámetro de envolvente por defecto o inferido con grado D se pregunta siempre y lo primero, aunque haya
    más preguntas que el tope."""
    from vellum.fase03_inferencia.resolutor.preguntas import MAX_ENGINEER, build_questions, critical_groups
    m = copy.deepcopy(resolved["30V07_rev1"].model)
    shell = next(c for c in m["components"] if c["type"] == "SHELL")
    shell["params"]["inner_diameter"] = {"b": "DEFAULT", "conf": 0, "rule": "TEST.DEFAULT@1", "v": 1000}
    assert ("SHELL", "inner_diameter") in critical_groups(m)
    eng = lambda model: [q for q in build_questions(model, _readings("30V07_rev1")) if q["audience"] == "ENGINEER"]
    before, qs = eng(resolved["30V07_rev1"].model), eng(m)
    assert f"{shell['id']}.inner_diameter" in qs[0]["field_paths"]
    # no le quita sitio a las demás: siguen las mismas (las que caben en el tope)
    assert [q["pattern_key"] for q in qs[1:]] == [q["pattern_key"] for q in before][:MAX_ENGINEER]


def test_shape_read_from_drawing_is_not_critical(resolved):
    from vellum.fase03_inferencia.resolutor.preguntas import critical_groups
    m = resolved["30V07_rev1"].model
    assert ("SHELL", "inner_diameter") not in critical_groups(m)


def test_schedule_sin_la_palabra():
    """«Sch.80», «SCH 80» y «80» son el mismo schedule (eran un conflicto GA ↔ hoja de datos); un espesor no se toca."""
    from vellum.fase03_inferencia.resolutor.a_to_em import _schedule
    assert {_schedule({"text": t}) for t in ("Sch.80", "SCH 80", "80", "schedule 80")} == {"80"}
    assert _schedule({"text": "40S"}) == "40S" and _schedule({"text": "XS"}) == "XS"
    assert _schedule({"text": "Thk. 26"}) == "Thk. 26" and _schedule({"text": ""}) is None

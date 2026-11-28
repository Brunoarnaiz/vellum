"""Capa de inferencia: rellenar, comprobar, arbitrar, diagnosticar y aprender por capas."""
import json

import pytest

from vellum.core.contrato import muestras as samples
from vellum.core.contrato import esquema as S
from vellum.fase03_inferencia.reglas import Scope, extract_rules, infer, params_from
from vellum.fase03_inferencia.reglas import backtest as B
from vellum.fase03_inferencia.reglas.base import Params
from vellum.fase03_inferencia.reglas.diagnostico import is_decidable, minimal_diagnoses
from vellum.fase03_inferencia.reglas.informe import CheckItem

NOTES = """V.5 The minimum distance to be maintained between welds shall be the largest of 80mm or three times the wall thickness.
V.18 Nozzles up to 2" size shall be LWN type except elbow joints.
V.30 Heads shall be 2:1 semi-ellipsoidal in one piece with an integral straight flange of 40 mm minimum.
V.38 All bolts shall be installed with at least three threads protrusion through the nuts at both sides.
V.40 Painting as per project specification."""


def test_never_overwrites_read_values(any_sample):
    before = {p: f.value for p, f in S.flatten(any_sample).items() if f.value is not None
              and f.method != S.Method.INFERRED}
    rep, done = infer(any_sample)
    after = S.flatten(done)
    for p, v in before.items():
        assert after[p].value == v, p
    for f in rep.filled:
        g = after[f.path]
        assert g.method == S.Method.INFERRED and g.status == S.Status.DRAFT and g.inference is not None
        assert g.inference.rule_id == f.rule_id and g.inference.explanation


def test_input_model_untouched_and_reproducible(vessel):
    raw = vessel.model_dump_json()
    a, ma = infer(vessel)
    b, mb = infer(vessel)
    assert vessel.model_dump_json() == raw
    assert ma.model_dump_json() == mb.model_dump_json()
    assert json.dumps(a.model_dump(), default=str) == json.dumps(b.model_dump(), default=str)


def test_shell_identity_fill_and_check(vessel):
    _, done = infer(vessel)
    assert S.mm(done.shell.outside_diameter) == pytest.approx(2024.0)
    assert done.shell.outside_diameter.inference.grade == "A"
    vessel.shell.outside_diameter = S.length(2100)
    rep, _ = infer(vessel)
    assert any(c.rule_id == "GEOM.SHELL_IDENTITY_CHECK@1" and not c.ok for c in rep.checks)


def test_notes_become_project_rules_with_citation():
    res = extract_rules(NOTES, "HDM-DEMO.pdf")
    got = {r.template: r.params for r in res.rules}
    assert got["WELD_MIN_DISTANCE"] == {"weld_min_distance_mm": 80.0, "weld_min_distance_t_factor": 3.0}
    assert got["LWN_BY_SIZE"]["lwn_max_nps"] == 2.0
    assert got["STRAIGHT_FLANGE_MIN"] == {"straight_flange_min_mm": 40.0}
    assert got["THREADS_PROTRUSION"] == {"threads_protrusion": 3}
    assert got["HEADS_2_1"] == {"default_head_type": "ellipsoidal_2_1"}
    assert res.unmatched == ["V.40 Painting as per project specification."]
    p = res.to_params(Params(), Scope.PROJECT)
    assert p.param("lwn_max_nps").scope == Scope.PROJECT and "HDM-DEMO.pdf" in p.param("lwn_max_nps").source


def test_layer_precedence():
    p = params_from(extra={"company": {"lwn_max_nps": 1.5}, "project": {"lwn_max_nps": 2.0}})
    assert p.get("lwn_max_nps") == 2.0 and p.param("lwn_max_nps").scope == Scope.PROJECT
    p.set("lwn_max_nps", 1.0, Scope.EQUIPMENT, "nota del GA")
    assert p.get("lwn_max_nps") == 1.0
    assert p.param("nut_height_factor").scope == Scope.PUBLIC


def test_project_rules_fill_and_check(vessel):
    vessel.nozzle("LI1").flange_type = S.Text()
    vessel.nozzle("N1").flange_type = S.Text()
    vessel.top_head.straight_flange = S.length(25)
    rep, done = infer(vessel, notes=[("HDM-DEMO.pdf", NOTES)])
    assert done.nozzle("LI1").flange_type.value == "LWN"
    assert done.nozzle("N1").flange_type.value == "WN"
    assert done.nozzle("LI1").flange_type.inference.scope == "project"
    assert S.mm(done.bottom_head.straight_flange) == 40.0
    bad = [c for c in rep.checks if c.rule_id == "HEAD.STRAIGHT_FLANGE_CHECK@1" and not c.ok]
    assert bad and "25" in bad[0].message
    assert rep.extracted_rules and all(r["doc"] == "HDM-DEMO.pdf" for r in rep.extracted_rules)


def test_rating_from_siblings_beats_min_class(vessel):
    vessel.nozzle("N3").rating = S.Integer()
    _, done = infer(vessel)
    f = done.nozzle("N3").rating
    assert f.value == 300 and f.inference.rule_id == "NOZ.SIBLING_MODE@1"


def test_min_class_when_no_siblings(vessel):
    for n in vessel.nozzles:
        n.rating = S.Integer()
    _, done = infer(vessel)
    f = done.nozzle("N1").rating
    assert f.inference.rule_id == "NOZ.MIN_CLASS@1" and f.inference.grade == "C"
    assert f.value in (150, 300) and len(f.inference.alternatives) >= 1


def test_implied_density_flags_impossible_operating_weight():
    m = samples.horizontal_drum()
    m.design.capacity = S.Volume()
    m.weights = S.Weights(empty=S.mass(91000), operating=S.mass(367600), test=S.mass(365600))
    m.design.fluid_density = S.Density(value=740, unit="kg/m3", confidence=0.9)
    rep, _ = infer(m)
    c = next(c for c in rep.failed if c.rule_id == "WGT.IMPLIED_DENSITY@1")
    assert c.actual == pytest.approx(1007.3, abs=0.5)
    assert "agua" in c.hypothesis
    assert rep.question is not None and rep.question.closes


def test_arbitration_picks_coherent_reading():
    m = samples.horizontal_drum()
    m.shell.tangent_length.conflicts = [S.Conflict(value=6000, unit="mm",
                                                   source=S.Source(doc="VESOR-DEMO.pdf", page=1))]
    rep, _ = infer(m)
    a = rep.arbitrations[0]
    assert a.path == "shell.tangent_length" and a.decidable and a.winner == 7200
    assert rep.question.path == "shell.tangent_length"


def test_minimal_diagnoses():
    flat = {"a": S.length(1, confidence=0.9), "b": S.length(1, confidence=0.4), "c": S.length(1, confidence=0.95)}
    for f in flat.values():
        f.method = S.Method.VECTOR_TEXT
    failed = [CheckItem(rule_id="R1", ok=False, fields=["a", "b"], message="", scope="physics", severity="error"),
              CheckItem(rule_id="R2", ok=False, fields=["b", "c"], message="", scope="physics", severity="error")]
    d = minimal_diagnoses(failed, flat)
    assert d[0].fields == ["b"] and is_decidable(d)
    assert all(len(x.fields) <= 2 for x in d)


def test_revisions_carry_forward_and_unexpected_delta(vessel):
    rev2 = vessel.model_copy(deep=True)
    rev2.rev = "B"
    rev2.weights.empty = S.Mass()
    rev2.support.skirt.height = S.length(2150)  # el faldón crece 150 mm y las elevaciones (desde la base) no
    rep, done = infer(rev2, prev=vessel)
    assert done.weights.empty.value == 9800 and done.weights.empty.inference.rule_id == "REV.CARRY_FORWARD@1"
    bad = [c for c in rep.failed if c.rule_id == "REV.UNEXPECTED_DELTA@1"]
    assert bad and any("N1" in c.message for c in bad)


def test_anchor_bolts(vessel):
    rep, _ = infer(vessel)
    proj = next(d for d in rep.derived if d.key == "support.skirt.anchor_projection")
    assert proj.value > 25 and "anillo 25" in proj.explanation
    emb = next(d for d in rep.derived if d.key == "support.skirt.anchor_embedment")
    assert emb.value is None and "cimentación" in emb.explanation
    rep, _ = infer(vessel, params_from(extra={"company": {"anchor_embedment_d": 15}, "project": {"anchor_grout_mm": 40}}))
    total = next(d for d in rep.derived if d.key == "support.skirt.anchor_length")
    assert total.value == pytest.approx(15 * 30 + next(d.value for d in rep.derived
                                                       if d.key == "support.skirt.anchor_projection"), abs=1)
    vessel.support.skirt.bolt_size = S.text("M32")
    rep, _ = infer(vessel)
    c = next(c for c in rep.checks if c.rule_id == "SUP.ANCHOR_SERIES@1")
    assert not c.ok and "M33" in c.hypothesis or "M30" in c.hypothesis


def test_stud_length(vessel):
    rep, _ = infer(vessel)
    studs = [d for d in rep.derived if d.key.endswith(".stud_length")]
    assert studs and all(d.value % 5 == 0 and d.value > 50 for d in studs)


def test_weld_seam_distance(vessel):
    vessel.nozzle("N3").elevation = S.length(2000 + 6000 - 60)  # junto a la TL superior (datum en la base)
    rep, _ = infer(vessel, notes=NOTES)
    bad = [c for c in rep.failed if c.rule_id == "WELD.NOZZLE_SEAM_DISTANCE@1"]
    assert bad and "N3" in bad[0].message

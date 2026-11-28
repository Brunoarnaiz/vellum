"""Viene de hack-tc03: ``tests/test_impact.py``."""
import csv
import io
import json

import pytest

from vellum.core.contrato import muestras as samples
from vellum.core.contrato import esquema as S
from vellum.fase06_revision.delta import diff
from vellum.fase06_revision.delta.impacto import Rules, portfolio, project_projection, summarize
from vellum.fase06_revision.delta.impacto import export_one_page_pdf, sensitivity


def _rev_b():
    b = samples.vertical_vessel()
    b.rev = "B"
    b.support.skirt.height = S.length(2150)
    for n in b.nozzles:
        if n.elevation.value is not None:
            n.elevation = S.length(n.elevation.value + 150)
    b.nozzle("LI2").elevation = S.length(6650 + 300)
    b.weights.operating = S.mass(27500)
    return b


def test_summary_disciplines_and_hours(vessel):
    b = _rev_b()
    s = summarize(diff(vessel, b), b, vessel)
    keys = {d.key for d in s.disciplines}
    assert {"civil", "estructuras", "tuberias", "equipo", "instrumentacion"} <= keys
    assert s.hours_equipment.min == 2 and s.hours_equipment.max == 4 and s.hours_equipment.label == "ESTIMACIÓN"
    assert s.cost is None and s.schedule_days is None  # sin tarifas reales no hay coste
    li2 = next(i for i in s.items if "LI2" in i.message)
    assert li2.conditions["servicio_instrumento"] and li2.conditions["cerca_de_plataforma"]
    assert "ESTIMACIÓN" in s.to_markdown()
    rows = list(csv.reader(io.StringIO(s.to_csv()), delimiter=";"))
    assert rows[0][0] == "tag" and len(rows) > 5
    json.loads(s.to_json())


def test_no_changes_no_hours(vessel):
    s = summarize(diff(vessel, vessel), vessel, vessel)
    assert s.hours_equipment is None and not s.disciplines


def test_cost_only_with_real_rates(vessel):
    b = _rev_b()
    s = summarize(diff(vessel, b), b, vessel, tarifa_eur_h=60, horas_por_dia=8)
    assert s.cost.central == pytest.approx(180) and s.schedule_days.max == pytest.approx(0.5)


def test_pending_not_counted(vessel):
    b = samples.vertical_vessel()
    b.design.design_pressure = S.pressure(12, confidence=0.2)
    s = summarize(diff(vessel, b), b, vessel)
    assert s.n_root_causes == 0 and s.pending and not s.disciplines


def test_projection_matches_tr_range():
    p = project_projection()
    assert (p.min, p.max) == (1800, 10000)
    assert sensitivity()[0]["rango_h"] > 0


def test_portfolio_and_pdf(vessel, tmp_path):
    b = _rev_b()
    s1 = summarize(diff(vessel, b), b, vessel)
    s2 = summarize(diff(vessel, vessel), vessel, vessel)
    pf = portfolio([s1, s2])
    assert pf.revisions == 2 and pf.revisions_with_changes == 1 and pf.hours_pending.max == 4
    assert export_one_page_pdf(s1, tmp_path / "r.pdf").exists()


def test_rules_are_versioned():
    r = Rules.load()
    assert r.version and "nozzle_moved" in r.reglas

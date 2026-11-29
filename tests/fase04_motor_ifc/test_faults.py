"""Faults al compilar: lo del propio JSON y la geometría, y lo de la fase 03 llegado ya ejecutado (sin importarla).

Viene de hack-tc03: ``tests/test_contract_json.py`` (``test_current_faults_still_report…``) y el comportamiento de
``detect_faults`` de ``ga2model/faults.py``.
"""
from types import SimpleNamespace

from vellum.core.contrato import esquema as S
from vellum.core.contrato import muestras as samples
from vellum.core.contrato.faults import FaultKind, FaultSeverity
from vellum.fase04_motor_ifc.faults import detect_faults


def test_current_faults_still_report_pending_data_and_refs_without_word_ids():
    model = samples.vertical_vessel()
    model.shell.tangent_length = S.Length(value_state="HOLD")
    model.shell.inside_diameter = S.length(2000, source=S.Source(doc="fixture.pdf", refs=[
        S.EvidenceRef(ref_type="SPAN", ref_id="span-1"),
    ]))
    report = detect_faults(model)
    assert any(f.rule == "REQUIRED_FIELD" and f.field == "shell.tangent_length" for f in report.blocking)
    assert any(f.rule == "NO_CITATION" and f.field == "shell.inside_diameter" for f in report.faults)


def test_geometry_assumptions_are_inferred_faults():
    m = samples.vertical_vessel()
    m.support.skirt.height = S.Length()
    rep = detect_faults(m)
    f = next(f for f in rep.faults if f.field == "support.skirt.height" and f.rule == "PARAMETRIC_DEFAULT")
    assert f.kind == FaultKind.INFERRED and f.severity == FaultSeverity.MINOR


def test_phase03_results_are_injected_not_imported():
    """Los validadores y las reglas de la fase 03 se pasan ya ejecutados: se usan por sus atributos."""
    m = samples.vertical_vessel()
    base = detect_faults(m)
    validacion = SimpleNamespace(findings=[
        SimpleNamespace(severity="error", fields=["weights.empty"], message="vacío > operación", code="WEIGHT_ORDER",
                        values={"empty": 9, "operating": 1}),
        SimpleNamespace(severity="warning", fields=["shell.thickness"], message="espesor raro", code="SHELL_T",
                        values={}),
        SimpleNamespace(severity="info", fields=[], message="nada", code="INFO", values={}),
    ])
    reglas = [
        SimpleNamespace(ok=True, severity="error", fields=[], message="", hypothesis=None, rule_id="R0",
                        expected=None, actual=None, scope="A"),
        SimpleNamespace(ok=False, severity="error", fields=["shell.inside_diameter"], message="OD ≠ ID + 2t",
                        hypothesis="posible errata", rule_id="GEO.OD@1", expected=2032, actual=2040, scope="A"),
    ]
    rep = detect_faults(m, validacion=validacion, comprobaciones=reglas)
    nuevos = {f.rule for f in rep.faults} - {f.rule for f in base.faults}
    assert nuevos == {"VAL:WEIGHT_ORDER", "VAL:SHELL_T", "INFER:GEO.OD@1"}
    por_regla = {f.rule: f for f in rep.faults}
    assert por_regla["VAL:WEIGHT_ORDER"].severity == FaultSeverity.BLOCKING
    assert por_regla["VAL:WEIGHT_ORDER"].values == {"empty": 9, "operating": 1}
    assert por_regla["VAL:SHELL_T"].severity == FaultSeverity.MINOR
    assert por_regla["INFER:GEO.OD@1"].kind == FaultKind.CONTRADICTORY      # «errata» en la hipótesis
    assert por_regla["INFER:GEO.OD@1"].message == "OD ≠ ID + 2t. posible errata"


def test_unbuildable_model_is_a_blocking_fault(monkeypatch):
    import vellum.fase04_motor_ifc.faults as F

    def rota(_m):
        raise ValueError("sin envolvente")

    monkeypatch.setattr(F, "build_assembly", rota)
    rep = F.detect_faults(samples.vertical_vessel())
    assert any(f.rule == "GEOMETRY_BUILD" and f.severity == FaultSeverity.BLOCKING for f in rep.faults)


def _inferido(v: float, grado: str, regla: str) -> S.Length:
    return S.Length(value=v, unit="mm", confidence=0.35, method=S.Method.INFERRED,
                    inference=S.Inference(grade=grado, rule_id=regla))


def test_forma_inferida_por_estadistica_bloquea_el_ifc():
    """Diámetro o TL-TL inferidos de grado D (sin respaldo del plano) dejan el IFC en borrador: mejor preguntar que
    publicar una forma inventada. La herencia de la otra revisión (lo leído allí) y los grados A–C no bloquean."""
    m = samples.vertical_vessel()
    m.shell.inside_diameter = _inferido(1300.0, "D", "SHELL.ID_FROM_MIN_PROJECTION@1")
    rep = detect_faults(m)
    assert [(f.field, f.kind) for f in rep.blocking if f.field == "shell.inside_diameter"] == \
        [("shell.inside_diameter", FaultKind.INFERRED)]
    assert "da la forma del IFC" in next(f.message for f in rep.blocking if f.field == "shell.inside_diameter")

    m.shell.inside_diameter = _inferido(1300.0, "D", "REV.CARRY_FORWARD@1")
    m.shell.tangent_length = _inferido(11800.0, "C", "SHELL.TL_FROM_CHAIN@1")
    rep = detect_faults(m)
    assert not [f for f in rep.blocking if f.field in ("shell.inside_diameter", "shell.tangent_length")]


def test_forma_por_defecto_bloquea():
    m = samples.vertical_vessel()
    m.shell.tangent_length = S.Length(value=10000.0, unit="mm", confidence=0.2, method=S.Method.INFERRED)
    rep = detect_faults(m)
    assert any(f.rule == "SHAPE_DEFAULT" and f.field == "shell.tangent_length" for f in rep.blocking)

"""Forma del JSON de EquipmentModel: compatibilidad 1.0.0 ↔ 1.1.0, evidencia tipada, estados y esquemas.

Viene de hack-tc03: tests/test_contract_json.py. Fuera: el test de detect_faults (va con el motor IFC, fase 04) y
la comparación con los JSON Schema generados de contracts/ (en vellum aún no se generan) y con RevisionDelta
(fase 06)."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from pydantic_core import PydanticSerializationError

from vellum.core.contrato import muestras as samples
from vellum.core.contrato import esquema as S
from vellum.core.contrato.faults import FaultReport

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("tag", samples.ALL)
def test_legacy_examples_keep_their_wire_shape_and_can_be_projected(tag):
    example = (ROOT / "examples" / "samples" / f"{tag}.json").read_text(encoding="utf-8")
    model = S.EquipmentModel.model_validate_json(example)
    current = S.EquipmentModel.model_validate(model.model_dump() | {"schema_version": S.JSON_SCHEMA_VERSION})

    assert model.schema_version == "1.0.0"
    assert current.schema_version == "1.1.0"
    assert S.to_v1(current) == model.model_dump(mode="json")
    assert S.content_hash(current) == S.content_hash(model)
    assert all("value_state" not in field.model_dump() for field in S.flatten(model).values())
    assert all("inference" not in field.model_dump() for field in S.flatten(model).values())


def test_typed_evidence_round_trips_with_legacy_word_ids():
    model = samples.vertical_vessel()
    source = S.Source(doc="fixture.pdf", page=2, word_ids=[17], refs=[
        S.EvidenceRef(ref_type="SPAN", ref_id="span-gad:02-017", page_id="doc-v2:p2", preproc_version="p1"),
        S.EvidenceRef(ref_type="TABLE_CELL", ref_id="table-gad:02-1", row=0, col=4),
    ])
    model.nozzle("N1").projection = S.length(1300, source=source, value_state=S.ValueState.VALUE)

    reloaded = S.EquipmentModel.model_validate_json(model.model_dump_json())

    assert reloaded.nozzle("N1").projection.source == source
    assert reloaded.nozzle("N1").projection.value_state is S.ValueState.VALUE
    assert "refs" not in S.Source(doc="fixture.pdf", word_ids=[17]).model_dump()


@pytest.mark.parametrize(
    "fields",
    [
        {"ref_type": "SPAN", "ref_id": "  "},
        {"ref_type": "SPAN", "ref_id": "s-1", "row": 0},
        {"ref_type": "TABLE_CELL", "ref_id": "t-1", "row": 0},
        {"ref_type": "TABLE_CELL", "ref_id": "t-1", "row": 0, "col": -1},
        {"ref_type": "TABLE_CELL", "ref_id": "t-1", "row": True, "col": 0},
        {"ref_type": "TABLE_CELL", "ref_id": "t-1", "row": 0, "col": "1"},
        {"ref_type": "HUMAN", "ref_id": "approval-1"},
    ],
)
def test_rejects_malformed_and_out_of_scope_evidence(fields):
    with pytest.raises(ValidationError):
        S.EvidenceRef.model_validate(fields)


@pytest.mark.parametrize("state", ["HOLD", "TBD", "NOT_APPLICABLE", "NOT_OBSERVED"])
def test_states_without_value_cannot_carry_geometry(state):
    assert S.Length(value_state=state).si_value is None
    with pytest.raises(ValidationError):
        S.Length(value_state=state, unit="mm", value=6000, status=S.Status.VALIDATED)
    with pytest.raises(ValidationError):
        S.Length(value_state=state, si_value=6.0)


def test_value_state_requires_a_value_and_accepts_zero():
    with pytest.raises(ValidationError):
        S.Length(value_state="VALUE")
    assert S.Length(value_state="VALUE", value=0, unit="mm").si_value == 0


def test_inference_metadata_is_passive_and_requires_a_matching_method():
    inference = S.Inference(grade="A", rule_id="GEOM.SHELL_IDENTITY@1", inputs=["shell.outside_diameter"])
    field = S.Length(value=2000, unit="mm", method=S.Method.INFERRED, inference=inference)
    assert S.Length.model_validate_json(field.model_dump_json()).inference == inference
    assert field.status is S.Status.DRAFT
    with pytest.raises(ValidationError):
        S.Length(value=2000, unit="mm", method=S.Method.VECTOR_TEXT, inference=inference)
    with pytest.raises(ValidationError):
        S.Inference(grade="Z", rule_id="GEOM.SHELL_IDENTITY@1")


@pytest.mark.parametrize("location", ["state", "inference", "source", "corroboration", "conflict"])
def test_legacy_version_and_projection_reject_meaningful_new_metadata(location):
    model = samples.vertical_vessel()
    field = model.shell.inside_diameter
    source = S.Source(doc="fixture.pdf", refs=[S.EvidenceRef(ref_type="SPAN", ref_id="s-1")])

    if location == "state":
        field.value_state = S.ValueState.VALUE
    elif location == "inference":
        field.method = S.Method.INFERRED
        field.inference = S.Inference(grade="A", rule_id="rule-1")
    elif location == "source":
        field.source = source
    elif location == "corroboration":
        field.also_in = [source]
    else:
        field.conflicts = [S.Conflict(value=2100, unit="mm", source=source)]

    with pytest.raises(ValueError, match="perdería"):
        S.to_v1(model)
    with pytest.raises(ValidationError, match="requieren schema_version 1.1.0"):
        S.EquipmentModel.model_validate(model.model_dump() | {"schema_version": "1.0.0"})


def test_rejects_unsupported_schema_version():
    model = samples.vertical_vessel()
    with pytest.raises(ValidationError, match="schema_version"):
        S.EquipmentModel.model_validate(model.model_dump() | {"schema_version": "1.2.0"})


def test_pending_state_and_numeric_assignments_are_checked_in_memory():
    model = samples.vertical_vessel()
    pending = S.Length(value_state="HOLD")

    with pytest.raises(ValueError, match="requiere value y si_value nulos"):
        model.shell.tangent_length.value_state = S.ValueState.HOLD
    with pytest.raises(ValueError, match="requiere value y si_value nulos"):
        pending.value = 6000
    with pytest.raises(ValueError, match="requiere value y si_value nulos"):
        pending.si_value = 6.0
    with pytest.raises(ValueError, match="ValueState"):
        pending.value_state = "BOGUS_STATE"
    assert pending.value_state is S.ValueState.HOLD
    assert pending.si_value is None
    assert model.shell.tangent_length.value_state is None


def test_serialization_rejects_bypassing_validation_with_model_copy():
    original = samples.vertical_vessel()
    field = original.shell.tangent_length.model_copy(update={"value_state": S.ValueState.HOLD})
    model = original.model_copy(update={"shell": original.shell.model_copy(update={"tangent_length": field})})

    with pytest.raises(PydanticSerializationError, match="requiere value y si_value nulos"):
        model.model_dump_json()


def test_serialization_rejects_metadata_added_to_loaded_legacy_model():
    model = S.EquipmentModel.model_validate(S.to_v1(samples.vertical_vessel()))
    model.shell.tangent_length.value_state = S.ValueState.VALUE

    with pytest.raises(PydanticSerializationError, match="requieren schema_version 1.1.0"):
        model.model_dump_json()


def test_serialization_rejects_mutated_version():
    model = samples.vertical_vessel()
    model.schema_version = "9.9.9"
    with pytest.raises(PydanticSerializationError, match="schema_version no soportada"):
        model.model_dump_json()


def test_legacy_input_rejects_explicit_empty_metadata():
    payload = S.to_v1(samples.vertical_vessel())
    payload["shell"]["inside_diameter"]["value_state"] = None

    with pytest.raises(ValidationError, match="requieren schema_version 1.1.0"):
        S.EquipmentModel.model_validate(payload)


def test_schema_versions_and_serialization_schemas_are_explicit():
    for mode in ("validation", "serialization"):
        equipment = S.EquipmentModel.model_json_schema(mode=mode)
        assert "schema_version" in equipment["required"]
        assert equipment["properties"]["schema_version"]["const"] == S.JSON_SCHEMA_VERSION
        assert "value_state" in equipment["$defs"]["Length"]["properties"]
        for model in (S.EquipmentModel, FaultReport):
            source = model.model_json_schema(mode=mode)["$defs"]["Source"]["properties"]
            assert {"doc", "word_ids", "refs"} <= source.keys()

import pytest
from pydantic import ValidationError

from donna.domain.artifact_ids import artifact_section_id
from donna.domain.ids import SectionId, VariableName
from donna.domain.variable_types import IntegerType, StringType
from donna.machine.artifacts import Artifact, VariableConfig
from donna.machine.errors import InvalidTransitionBinding, InvalidTransitionDestination, UnassignedTransitionSource
from donna.machine.operations import (
    AutomaticTransition,
    FsmMode,
    OperationConfig,
    OperationMeta,
    WorkflowMeta,
    prepare_transition,
    validate_transition,
)
from donna.machine.tests import make
from donna.machine.tests.helpers import native_values


def transition_artifact(*inputs: str) -> Artifact:
    workflow = make.artifact_section(
        primary=True,
        meta=WorkflowMeta(
            vars={
                VariableName("report"): VariableConfig(default="default"),
                VariableName("pending"): VariableConfig(),
                VariableName("price"): VariableConfig.model_validate({"type": "decimal"}),
            }
        ),
    )
    source = make.artifact_section(
        id=SectionId("start"),
        meta=OperationMeta(
            allowed_transitions={make.SECONDARY_SECTION_ID},
            inputs=[VariableName("incoming")],
            vars={
                VariableName("incoming"): VariableConfig(),
                VariableName("label"): VariableConfig(default=""),
                VariableName("count"): VariableConfig.model_validate({"type": "integer", "default": 0}),
                VariableName("unassigned"): VariableConfig(),
            },
        ),
    )
    destination = make.artifact_section(
        id=make.SECONDARY_SECTION_ID,
        meta=OperationMeta(
            fsm_mode=FsmMode.final,
            allowed_transitions=set(),
            inputs=[VariableName(name) for name in inputs],
            vars={
                VariableName("message"): VariableConfig(),
                VariableName("copy"): VariableConfig(),
                VariableName("attempt"): VariableConfig.model_validate({"type": "integer", "default": 0}),
            },
        ),
    )
    return make.artifact([workflow, source, destination])


class TestAutomaticTransition:
    def test_model_validate__bare_id_has_no_bindings(self) -> None:
        transition = AutomaticTransition.model_validate("review")

        assert transition.id == SectionId("review")
        assert transition.inputs_from == {}

    def test_model_validate__parses_destination_inputs_and_source_names(self) -> None:
        transition = AutomaticTransition.model_validate({"id": "review", "inputs_from": {"message": "report"}})

        assert transition.id == SectionId("review")
        assert transition.inputs_from == {VariableName("message"): VariableName("report")}

    @pytest.mark.parametrize(
        "invalid",
        [
            {"id": "review"},
            {"inputs_from": {}},
            {"id": "review", "inputs_from": {}, "extra": 1},
            {"id": "review", "inputs_from": ["report"]},
            {"id": "review", "inputs_from": {" bad": "report"}},
            {"id": "review", "inputs_from": {"message": "bad "}},
        ],
    )
    def test_model_validate__rejects_invalid_transition_tables(self, invalid: dict[str, object]) -> None:
        with pytest.raises(ValidationError):
            AutomaticTransition.model_validate(invalid)


class TestOperationConfig:
    def test_model_validate__defers_workflow_name_resolution(self) -> None:
        config = OperationConfig.model_validate(
            {"id": "done", "kind": "donna.lib.finish", "contract": {"inputs": ["summary"]}}
        )

        assert config.contract.inputs == [VariableName("summary")]
        assert config.vars == {}

    def test_model_validate__reports_each_repeated_input(self) -> None:
        with pytest.raises(ValidationError) as caught:
            OperationConfig.model_validate(
                {"id": "done", "kind": "donna.lib.finish", "contract": {"inputs": ["x", "y", "x", "y"]}}
            )

        assert [error["loc"] for error in caught.value.errors()] == [
            ("contract", "inputs", 2),
            ("contract", "inputs", 3),
        ]


class TestValidateTransition:
    @pytest.mark.parametrize("destination", ["missing", "workflow"])
    def test_requires_an_operation_in_the_artifact(self, destination: str) -> None:
        artifact = transition_artifact()
        source = artifact.get_section(SectionId("start")).unwrap()
        transition = ("goto_on_code.124", AutomaticTransition.model_validate(destination))

        [error] = validate_transition(artifact, source, transition, extra_sources={}).unwrap_err()

        assert isinstance(error, InvalidTransitionDestination)
        assert error.artifact_id == artifact.id
        assert error.section_id == source.id
        assert error.destination_id == SectionId(destination)
        assert error.field == "goto_on_code.124"

    @pytest.mark.parametrize("name", ["incoming", "label", "pending", "generated"])
    def test_accepts_visible_sources_of_the_input_type(self, name: str) -> None:
        artifact = transition_artifact("message", "attempt")
        source = artifact.get_section(SectionId("start")).unwrap()
        route = AutomaticTransition.model_validate(
            {"id": "next", "inputs_from": {"message": name, "attempt": "count"}}
        )

        result = validate_transition(
            artifact, source, ("goto", route), extra_sources={VariableName("generated"): StringType.name}
        )

        assert result.is_ok()

    @pytest.mark.parametrize(
        ("input_name", "bindings", "invalid"),
        [
            ("message", {}, "message"),
            ("message", {"message": "missing"}, "message"),
            ("message", {"message": "unassigned"}, "message"),
            ("message", {"message": "count"}, "message"),
            ("message", {"message": "price"}, "message"),
            ("attempt", {"copy": "report"}, "copy"),
            ("unknown", {"unknown": "report"}, "unknown"),
        ],
    )
    def test_reports_invalid_bindings(self, input_name: str, bindings: dict[str, str], invalid: str) -> None:
        artifact = transition_artifact(input_name)
        source = artifact.get_section(SectionId("start")).unwrap()
        route = AutomaticTransition.model_validate({"id": "next", "inputs_from": bindings})

        [error] = validate_transition(artifact, source, ("goto", route), extra_sources={}).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.artifact_id == artifact.id
        assert error.section_id == source.id
        assert error.destination_id == route.id
        assert error.field == "goto"
        assert error.input_name == VariableName(invalid)
        assert error.reason


class TestPrepareTransition:
    def test_all_bindings_read_the_same_pending_values_before_assigning_inputs(self) -> None:
        artifact = transition_artifact("report", "message", "copy")
        task = make.task().replace(variables=make.variables(report="old"))
        unit = make.work_unit(
            operation_id=artifact_section_id(artifact.id, "start"), variables=make.variables(incoming="")
        )
        route = AutomaticTransition.model_validate(
            {"id": "next", "inputs_from": {"report": "generated", "message": "report", "copy": "incoming"}}
        )
        updates = make.variables(report="published")

        changes = prepare_transition(
            artifact,
            task,
            unit,
            ("goto", route),
            extra_sources=make.variables(generated="replacement"),
            workflow_updates=updates,
        ).unwrap()

        assert native_values(task.variables) == {"report": "old"}
        assert native_values(updates) == {"report": "published"}
        state = make.mutable_state(tasks=[task])
        state.apply_changes(changes)
        assert native_values(state.tasks[0].variables) == {"report": "replacement"}
        [visit] = state.work_units
        assert visit.operation_id == make.SECONDARY_OPERATION_ID
        assert native_values(visit.variables) == {"message": "published", "copy": "", "attempt": 0}
        assert visit.variables[VariableName("attempt")].type.name == IntegerType.name

    @pytest.mark.parametrize(("initial", "expected"), [({}, "default"), ({"report": "existing"}, "existing")])
    def test_keeps_workflow_values_and_applies_defaults_to_a_fresh_visit(
        self, initial: dict[str, str], expected: str
    ) -> None:
        artifact = transition_artifact("report", "message", "attempt")
        task = make.task().replace(variables=make.variables(**initial))
        unit = make.work_unit(
            operation_id=artifact_section_id(artifact.id, "start"), variables=make.variables(incoming="private")
        )
        route = AutomaticTransition.model_validate({"id": "next", "inputs_from": {"message": "label"}})

        changes = prepare_transition(artifact, task, unit, ("goto", route), extra_sources={}, workflow_updates={})

        state = make.mutable_state(tasks=[task])
        state.apply_changes(changes.unwrap())
        assert native_values(state.tasks[0].variables) == {"report": expected}
        assert state.tasks[0].variables[VariableName("report")].type.name == StringType.name
        assert native_values(state.work_units[0].variables) == {"message": "", "attempt": 0}

    @pytest.mark.parametrize(("name", "bindings"), [("message", {"message": "pending"}), ("pending", {})])
    def test_reports_unassigned_explicit_and_implicit_sources(self, name: str, bindings: dict[str, str]) -> None:
        artifact = transition_artifact(name)
        task = make.task().replace(variables=make.variables(report="old"))
        unit = make.work_unit(
            operation_id=artifact_section_id(artifact.id, "start"), variables=make.variables(incoming="text")
        )
        route = AutomaticTransition.model_validate({"id": "next", "inputs_from": bindings})

        result = prepare_transition(
            artifact, task, unit, ("goto", route), extra_sources={}, workflow_updates=make.variables(report="new")
        )

        [error] = result.unwrap_err()
        assert isinstance(error, UnassignedTransitionSource)
        assert error.artifact_id == artifact.id
        assert error.section_id == SectionId("start")
        assert error.destination_id == route.id
        assert error.field == "goto"
        assert error.input_name == VariableName(name)
        assert error.variable_name == VariableName("pending")
        assert native_values(task.variables) == {"report": "old"}

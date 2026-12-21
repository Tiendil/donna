from collections.abc import Iterator

import pytest
from llm_tool_cli.core.errors import EnvironmentError
from llm_tool_cli.core.result import Err
from pytest_mock import MockerFixture

from donna.domain.artifact_ids import artifact_section_id
from donna.domain.entities import VariableValue
from donna.domain.errors import InvalidVariableText
from donna.domain.ids import SectionId, VariableName
from donna.domain.variable_types import IntegerType, StringType
from donna.machine.artifacts import Artifact, VariableConfig
from donna.machine.calls import ChildOutput, OperationCall
from donna.machine.errors import (
    InvalidOperationInputValue,
    InvalidOperationTransition,
    InvalidTransitionBinding,
    InvalidWorkflowInputValue,
    MissingOperationInput,
    MissingWorkflowInput,
    NoPendingRetry,
    PrimitiveNotAvailable,
    UnassignedTransitionSource,
    UndeclaredOperationInput,
    UndeclaredRetryVariable,
    UnexpectedOperationInput,
    UnexpectedWorkflowInput,
    WorkflowInputTypeMismatch,
)
from donna.machine.operations import OperationMeta, Transition, WorkflowCallMeta, WorkflowMeta
from donna.machine.primitives import Primitive
from donna.machine.state import MutableState
from donna.machine.state_transitions import (
    _operation_entry_changes,
    _parse_input,
    _parse_operation_inputs,
    prepare_action_transition,
    prepare_retry_assignments,
    prepare_return_to_caller,
    prepare_transition,
    prepare_workflow_return,
    prepare_workflow_start,
)
from donna.machine.tasks import ReturnToCaller, ReturnToCli
from donna.machine.tests import make
from donna.machine.tests.helpers import MachineServices, native_values, services_scope
from donna.workspaces.tests.fixtures import default_workspace_config

__all__ = ["default_workspace_config"]


def workflow_artifact(meta: WorkflowMeta) -> Artifact:
    return make.artifact([make.artifact_section(primary=True, meta=meta)])


class TestParseInput:
    def test_pairs_the_native_value_with_its_type(self) -> None:
        assert _parse_input(VariableName("x"), make.variable(0).type, " +0051 ").unwrap() == make.variable(51)

    def test_translates_only_invalid_text_in_a_mixed_failure(self, mocker: MockerFixture) -> None:
        name = VariableName("x")
        invalid = InvalidVariableText(variable_type=IntegerType.name, expected="digits")
        other = EnvironmentError(code="other", message="Other error")
        mocker.patch.object(IntegerType, "parse_text", return_value=Err([invalid, other]))
        variable_type = make.variable(0).type
        operation_id = make.SECONDARY_OPERATION_ID

        assert _parse_input(name, variable_type, "bad").unwrap_err() == [
            InvalidWorkflowInputValue(variable_name=name, variable_type=IntegerType.name, expected="digits"),
            other,
        ]
        assert _parse_input(name, variable_type, "bad", operation_id=operation_id).unwrap_err() == [
            InvalidOperationInputValue(
                operation_id=operation_id, variable_name=name, variable_type=IntegerType.name, expected="digits"
            ),
            other,
        ]


def _return_artifact(*, source: str | ChildOutput = "local") -> Artifact:
    call = make.workflow_call(
        "call", outputs_from={"report": "summary", "local": "text"}, next_inputs_from={"copy": source}
    )
    workflow = WorkflowMeta(vars={VariableName(key): make.string_config() for key in ("report", "pending")})
    destination = OperationMeta(
        allowed_transitions=[],
        vars={VariableName("copy"): make.string_config(default="fallback")},
        inputs=[VariableName("report"), VariableName("copy")],
    )
    return make.artifact(
        [
            make.artifact_section(primary=True, meta=workflow),
            call,
            make.artifact_section(id=make.SECONDARY_SECTION_ID, meta=destination),
        ]
    )


class TestPrepareReturnToCaller:
    @pytest.fixture
    def child(self) -> WorkflowMeta:
        text, summary, count = map(VariableName, ("text", "summary", "count"))
        declarations = {name: make.string_config() for name in (text, summary, count)}
        return WorkflowMeta(vars=declarations, outputs=[text, summary, count])

    def test_counts_mapped_outputs_for_implicit_and_explicit_inputs(self, child: WorkflowMeta) -> None:
        artifact = _return_artifact()
        call = artifact.get_section(SectionId("call")).unwrap()
        task = make.task()
        unit = make.work_unit(operation_id=artifact_section_id(artifact.id, call.id))

        target = prepare_return_to_caller(artifact, call, task, unit.visit, child).unwrap()

        assert target.caller == unit.visit
        assert target.outputs_from == {"report": "summary", "local": "text"}
        assert target.next_operation_id.inputs_from == {"copy": "local"}
        assert task.variables == unit.visit.variables == {}

    def test_includes_declared_outputs_without_capture_targets(self, child: WorkflowMeta) -> None:
        output = ChildOutput(name=VariableName("count"))
        artifact = _return_artifact(source=output)
        call = artifact.get_section(SectionId("call")).unwrap()
        unit = make.work_unit(operation_id=artifact_section_id(artifact.id, call.id))

        target = prepare_return_to_caller(artifact, call, make.task(), unit.visit, child).unwrap()

        assert target.next_operation_id.inputs_from == {VariableName("copy"): output}

    def test_unassigned_explicit_source_fails_even_with_a_destination_default(self, child: WorkflowMeta) -> None:
        artifact = _return_artifact(source="pending")
        call = artifact.get_section(SectionId("call")).unwrap()
        unit = make.work_unit(operation_id=artifact_section_id(artifact.id, call.id))

        [error] = prepare_return_to_caller(artifact, call, make.task(), unit.visit, child).unwrap_err()

        assert isinstance(error, UnassignedTransitionSource)
        assert error.section_id == call.id
        assert error.input_name == "copy"
        assert error.variable_name == "pending"


class TestPrepareWorkflowReturn:
    def test_rechecks_saved_bindings_and_destination_under_the_callers_current_field(self) -> None:
        primary, call, destination = _return_artifact().sections
        assert isinstance(call.meta, WorkflowCallMeta)
        current = Transition(destination_id=call.id, field="then", inputs_from={})
        call = call.replace(meta=call.meta.replace(allowed_transitions=[current]))
        artifact = make.artifact([primary, call, destination])
        unit = make.work_unit(operation_id=artifact_section_id(artifact.id, "call"))
        saved = ReturnToCaller(
            caller=unit.visit,
            outputs_from={VariableName("report"): VariableName("summary")},
            next_operation_id=OperationCall.model_validate({"id": "next", "inputs_from": {"copy": "local"}}),
        )

        with services_scope(MachineServices(artifact=artifact)):
            [error] = prepare_workflow_return(make.task(), saved, make.variables(summary="ready")).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.input_name == "copy"
        assert error.section_id == "call"
        assert error.field == "then"
        assert error.destination_id == saved.next_operation_id.id

    def test_reads_saved_bindings_from_the_same_snapshot_before_overwriting_the_workflow_value(self) -> None:
        artifact = _return_artifact()
        unit = make.work_unit(
            operation_id=artifact_section_id(artifact.id, "call"), variables=make.variables(label="visit")
        )
        task = make.task().replace(variables=make.variables(report="previous"))
        saved = ReturnToCaller(
            caller=unit.visit,
            outputs_from={VariableName("report"): VariableName("text")},
            next_operation_id=OperationCall.model_validate(
                {"id": "next", "inputs_from": {"report": "label", "copy": "report"}}
            ),
        )

        with services_scope(MachineServices(artifact=artifact)):
            changes = prepare_workflow_return(task, saved, make.variables(text="", summary="ignored")).unwrap()

        assert native_values(task.variables) == {"report": "previous"}
        state = make.mutable_state(tasks=[task])
        state.apply_changes(changes)
        assert native_values(state.tasks[0].variables) == {"report": "visit"}
        [queued] = state.work_units
        assert queued.visit.task_id == task.id
        assert queued.visit.operation_id == make.SECONDARY_OPERATION_ID
        assert native_values(queued.visit.variables) == {"copy": ""}

    @pytest.fixture
    def direct_return(self) -> ReturnToCaller:
        unit = make.work_unit(operation_id=artifact_section_id(make.ARTIFACT_ID, "call"))
        return ReturnToCaller(
            caller=unit.visit,
            outputs_from={},
            next_operation_id=OperationCall(
                id=make.SECONDARY_SECTION_ID,
                inputs_from={VariableName("copy"): ChildOutput(name=VariableName("report"))},
            ),
        )

    def test_direct_child_output_is_distinct_from_the_caller_variable_with_the_same_name(
        self, direct_return: ReturnToCaller
    ) -> None:
        task = make.task().replace(variables=make.variables(report="caller"))

        with services_scope(MachineServices(artifact=_return_artifact())):
            changes = prepare_workflow_return(task, direct_return, make.variables(report="child")).unwrap()

        state = make.mutable_state(tasks=[task])
        state.apply_changes(changes)
        assert state.tasks[0].variables == make.variables(report="caller")
        assert state.work_units[0].visit.variables == make.variables(copy="child")

    @pytest.mark.parametrize("outputs", [{}, make.variables(report=42)])
    def test_direct_forwarding_rechecks_the_child_output_before_return(
        self, direct_return: ReturnToCaller, outputs: dict[VariableName, VariableValue[object]]
    ) -> None:
        task = make.task().replace(variables=make.variables(report="caller"))

        with services_scope(MachineServices(artifact=_return_artifact())):
            [error] = prepare_workflow_return(task, direct_return, outputs).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.input_name == "copy"
        assert error.field == "next"
        assert task.variables == make.variables(report="caller")

    def test_failure_to_reload_the_caller_preserves_the_original_error(self) -> None:
        failure = EnvironmentError(code="unavailable", message="Cannot load caller")
        unit = make.work_unit(operation_id=artifact_section_id(make.ARTIFACT_ID, "call"))
        target = ReturnToCaller(
            caller=unit.visit,
            outputs_from={},
            next_operation_id=OperationCall(id=make.SECONDARY_SECTION_ID, inputs_from={}),
        )

        with services_scope(MachineServices(artifact_error=[failure])):
            result = prepare_workflow_return(make.task(), target, {})

        assert result.unwrap_err() == [failure]


class TestPrepareWorkflowStart:
    @pytest.fixture(autouse=True)
    def machine_context(self) -> Iterator[MachineServices]:
        context = MachineServices(primitive=Primitive())
        with services_scope(context):
            yield context

    def test_rejects_an_invalid_artifact_before_checking_inputs(self, machine_context: MachineServices) -> None:
        failure = PrimitiveNotAvailable(import_path="example.missing", module_path="example")
        machine_context.primitives.error = [failure]
        x = VariableName("x")
        artifact = workflow_artifact(WorkflowMeta(vars={x: make.string_config()}, inputs=[x]))

        assert prepare_workflow_start(artifact, {}).unwrap_err() == [failure]
        assert machine_context.output.journal_records == []

    @pytest.mark.usefixtures("default_workspace_config")
    def test_uses_cached_defaults_and_title_on_application(self, machine_context: MachineServices) -> None:
        x = VariableName("x")
        workflow = WorkflowMeta(
            vars={
                x: make.string_config(default="original"),
                VariableName("y"): VariableConfig.model_validate({"type": "integer", "default": 0}),
                VariableName("z"): make.string_config(),
            },
            inputs=[x],
        )
        cached = workflow.replace(vars={**workflow.vars, x: make.string_config(default="")})
        primary = make.artifact_section(primary=True, title="Cached workflow", meta=cached)

        change = prepare_workflow_start(workflow_artifact(workflow), {}).unwrap()

        assert change.primary_section_id == make.PRIMARY_OPERATION_ID
        assert change.inputs == {}
        assert isinstance(change.return_to, ReturnToCli)
        state = machine_context.caches.state.load().unwrap().mutator()
        assert state == MutableState.build()
        assert machine_context.output.journal_records == []

        machine_context.artifacts.artifact = make.artifact([primary])
        change.apply_to(state)

        [task] = state.tasks
        assert task.variables == make.variables(x="", y=0)
        [record] = machine_context.output.journal_records
        assert record.message == "Start workflow `Cached workflow`"

    @pytest.mark.usefixtures("default_workspace_config")
    @pytest.mark.parametrize("value", [" +000 ", make.variable(0)])
    def test_prepares_only_supplied_inputs_and_preserves_empty_overrides(
        self, value: str | VariableValue[object], machine_context: MachineServices
    ) -> None:
        x, y, z = map(VariableName, "xyz")
        workflow = WorkflowMeta(
            vars={
                x: VariableConfig.model_validate({"type": "integer"}),
                y: make.string_config(default="default"),
                z: make.string_config(default="private"),
            },
            inputs=[x, y],
        )
        artifact = workflow_artifact(workflow)
        machine_context.artifacts.artifact = artifact
        state = MutableState.build()

        change = prepare_workflow_start(artifact, {x: value, y: ""}).unwrap()

        assert change.inputs == make.variables(x=0, y="")

        change.apply_to(state)

        assert state.tasks[0].variables == make.variables(x=0, y="", z="private")

    def test_rejects_typed_text_even_when_it_would_parse_as_the_target_type(self) -> None:
        x = VariableName("x")
        workflow = WorkflowMeta(vars={x: VariableConfig.model_validate({"type": "integer"})}, inputs=[x])

        [error] = prepare_workflow_start(workflow_artifact(workflow), {x: make.variable("42")}).unwrap_err()

        assert isinstance(error, WorkflowInputTypeMismatch)
        assert error.variable_name == x
        assert error.variable_type == IntegerType.name
        assert error.actual_type == StringType.name

    def test_reports_a_missing_required_input(self) -> None:
        x = VariableName("x")
        workflow = WorkflowMeta(vars={x: make.string_config()}, inputs=[x])

        [error] = prepare_workflow_start(workflow_artifact(workflow), {}).unwrap_err()

        assert isinstance(error, MissingWorkflowInput)
        assert error.variable_name == x
        assert error.variable_type == StringType.name

    def test_reports_unexpected_names_in_caller_order_then_missing_inputs_in_contract_order(self) -> None:
        w, x, y, z = map(VariableName, "wxyz")
        workflow = WorkflowMeta(vars={x: make.string_config(), y: make.string_config()}, inputs=[y, x])

        errors = prepare_workflow_start(workflow_artifact(workflow), {z: "1", w: "2"}).unwrap_err()

        assert errors == [
            UnexpectedWorkflowInput(variable_name=z),
            UnexpectedWorkflowInput(variable_name=w),
            MissingWorkflowInput(variable_name=y, variable_type=StringType.name),
            MissingWorkflowInput(variable_name=x, variable_type=StringType.name),
        ]

    @pytest.mark.parametrize("name", [VariableName("x"), VariableName("y")])
    def test_rejects_output_only_and_unknown_names(self, name: VariableName) -> None:
        x = VariableName("x")
        workflow = WorkflowMeta(vars={x: make.string_config()}, outputs=[x])

        [error] = prepare_workflow_start(workflow_artifact(workflow), {name: "value"}).unwrap_err()

        assert isinstance(error, UnexpectedWorkflowInput)
        assert error.variable_name == name

    @pytest.mark.parametrize("value", ["", "invalid"])
    def test_invalid_assignment_does_not_fall_back_to_default(self, value: str) -> None:
        x = VariableName("x")
        workflow = WorkflowMeta(vars={x: VariableConfig.model_validate({"type": "integer", "default": 1})}, inputs=[x])

        [error] = prepare_workflow_start(workflow_artifact(workflow), {x: value}).unwrap_err()

        assert isinstance(error, InvalidWorkflowInputValue)
        assert error.variable_name == x
        assert error.variable_type == IntegerType.name
        assert error.expected


class TestOperationEntryChanges:
    def test_splits_assignments_by_owner_and_adds_defaults_for_other_locals(self) -> None:
        artifact = make.transition_artifact("message", "pending")
        destination = artifact.get_section(make.SECONDARY_SECTION_ID).unwrap().meta
        assert isinstance(destination, OperationMeta)
        state = make.mutable_state(tasks=[make.task()])
        assignments = make.variables(message="local", pending="workflow")

        changes = _operation_entry_changes(make.TASK_ID, make.SECONDARY_OPERATION_ID, destination, assignments)
        state.apply_changes(changes)

        assert state.tasks[0].variables == make.variables(pending="workflow")
        [queued] = state.work_units
        assert queued.visit.variables == make.variables(message="local", attempt=0)


class TestPrepareActionTransition:
    def test_rejects_an_automatic_destination_even_without_bindings(self) -> None:
        primary, source, target = make.transition_artifact().sections
        route = Transition(destination_id=target.id, field="goto", inputs_from={})
        source = source.replace(meta=OperationMeta(allowed_transitions=[route]))
        artifact = make.artifact([primary, source, target])
        operation_id = artifact_section_id(artifact.id, source.id)

        with services_scope(MachineServices(artifact=artifact)):
            result = prepare_action_transition(make.task(), operation_id, make.SECONDARY_OPERATION_ID, {})

        assert result.unwrap_err() == [
            InvalidOperationTransition(operation_id=operation_id, next_operation_id=make.SECONDARY_OPERATION_ID)
        ]

    def test_prepares_typed_inputs_without_mutating_the_task(self) -> None:
        artifact = make.transition_artifact("report", "attempt")
        source = artifact_section_id(artifact.id, "start")
        task = make.task().replace(variables=make.variables(report="old"))
        inputs = {VariableName("report"): "new", VariableName("attempt"): "+0051"}

        with services_scope(MachineServices(artifact=artifact)):
            changes = prepare_action_transition(task, source, make.SECONDARY_OPERATION_ID, inputs).unwrap()

        assert task.variables == make.variables(report="old")
        state = make.mutable_state(tasks=[task])
        state.apply_changes(changes)
        assert state.tasks[0].variables == make.variables(report="new")
        assert state.work_units[0].visit.variables == make.variables(attempt=51)

    def test_propagates_artifact_lookup_failure(self) -> None:
        failure = EnvironmentError(code="unavailable", message="Cannot load workflow")
        source = artifact_section_id(make.ARTIFACT_ID, "start")
        with services_scope(MachineServices(artifact_error=[failure])):
            result = prepare_action_transition(make.task(), source, make.SECONDARY_OPERATION_ID, {})

        assert result.unwrap_err() == [failure]


class TestPrepareRetryAssignments:
    @pytest.mark.parametrize("queued", [False, True])
    def test_requires_a_failed_visit(self, queued: bool) -> None:
        unit = make.work_unit() if queued else None
        with services_scope(MachineServices(artifact=make.transition_artifact())):
            result = prepare_retry_assignments(unit, {VariableName("pending"): "value"})

        assert result.unwrap_err() == [NoPendingRetry()]

    def test_updates_only_supplied_variables_in_their_declared_scopes(self) -> None:
        artifact = make.transition_artifact("message")
        task = make.task().replace(variables=make.variables(report="current"))
        unit = make.work_unit(
            operation_id=make.SECONDARY_OPERATION_ID, variables=make.variables(message="saved", attempt=9)
        ).replace(awaiting_retry=True)
        assignments = {VariableName("pending"): " a=b ", VariableName("copy"): "", VariableName("attempt"): "+0051"}

        with services_scope(MachineServices(artifact=artifact)):
            changes = prepare_retry_assignments(unit, assignments).unwrap()

        assert unit.visit.variables == make.variables(message="saved", attempt=9)
        state = make.mutable_state(tasks=[task], work_units=[unit])
        state.apply_changes(changes)
        assert state.tasks[0].variables == make.variables(report="current", pending=" a=b ")
        expected = unit.visit.replace(variables=make.variables(message="saved", copy="", attempt=51))
        assert state.work_units == [unit.replace(visit=expected)]

    def test_workflow_entry_updates_the_task_without_creating_locals(self) -> None:
        unit = make.work_unit().replace(awaiting_retry=True)
        state = make.mutable_state(tasks=[make.task()], work_units=[unit])

        with services_scope(MachineServices(artifact=make.transition_artifact())):
            changes = prepare_retry_assignments(unit, {VariableName("pending"): "value"}).unwrap()

        state.apply_changes(changes)
        assert state.tasks[0].variables == make.variables(pending="value")
        assert state.work_units[0].visit.variables == {}

    @pytest.mark.parametrize(("section", "name"), [("workflow", "attempt"), ("next", "incoming"), ("next", "unknown")])
    def test_rejects_names_outside_the_failed_visit(self, section: str, name: str) -> None:
        unit = make.work_unit(operation_id=make.section_parts(section).full_id).replace(awaiting_retry=True)

        with services_scope(MachineServices(artifact=make.transition_artifact())):
            result = prepare_retry_assignments(unit, {VariableName(name): "1"})

        assert result.unwrap_err() == [
            UndeclaredRetryVariable(operation_id=unit.visit.operation_id, variable_name=VariableName(name))
        ]

    def test_checks_a_local_override_against_its_declared_type_before_changing_any_value(self) -> None:
        unit = make.work_unit(operation_id=make.SECONDARY_OPERATION_ID).replace(awaiting_retry=True)
        assignments = {VariableName("copy"): "first", VariableName("attempt"): "invalid"}

        with services_scope(MachineServices(artifact=make.transition_artifact())):
            [error] = prepare_retry_assignments(unit, assignments).unwrap_err()

        assert isinstance(error, InvalidOperationInputValue)
        assert error.operation_id == unit.visit.operation_id
        assert error.variable_name == VariableName("attempt")
        assert error.variable_type == IntegerType.name
        assert unit.visit.variables == {}

    def test_propagates_workflow_lookup_failure(self) -> None:
        failure = EnvironmentError(code="unavailable", message="Cannot load workflow")
        unit = make.work_unit().replace(awaiting_retry=True)

        with services_scope(MachineServices(artifact_error=[failure])):
            result = prepare_retry_assignments(unit, {VariableName("x"): "value"})

        assert result.unwrap_err() == [failure]


class TestParseOperationInputs:
    @pytest.fixture
    def destination(self) -> OperationMeta:
        artifact = make.transition_artifact("pending", "message", "attempt")
        destination = artifact.get_section(make.SECONDARY_SECTION_ID).unwrap().meta
        assert isinstance(destination, OperationMeta)
        return destination

    def test_only_parses_explicit_inputs(self, destination: OperationMeta) -> None:
        pending = VariableName("pending")
        inputs = {VariableName("message"): " a=b ", VariableName("attempt"): "+0051"}
        workflow_vars = {pending: make.string_config()}

        result = _parse_operation_inputs(
            make.section_parts("next"),
            destination,
            inputs,
            workflow_vars=workflow_vars,
            assigned_workflow_vars={pending},
        )

        assert result.unwrap() == make.variables(message=" a=b ", attempt=51)

    def test_reports_unexpected_names_in_caller_order_then_missing_inputs_in_contract_order(
        self, destination: OperationMeta
    ) -> None:
        target = make.SECONDARY_OPERATION_ID
        inputs = {VariableName("report"): "ignored", VariableName("copy"): "1"}
        workflow_vars = {VariableName("pending"): make.string_config(), VariableName("report"): make.string_config()}

        errors = _parse_operation_inputs(
            make.section_parts("next"), destination, inputs, workflow_vars=workflow_vars, assigned_workflow_vars=set()
        ).unwrap_err()

        assert errors == [
            UnexpectedOperationInput(operation_id=target, variable_name=VariableName("report")),
            UnexpectedOperationInput(operation_id=target, variable_name=VariableName("copy")),
            MissingOperationInput(
                operation_id=target, variable_name=VariableName("pending"), variable_type=StringType.name
            ),
            MissingOperationInput(
                operation_id=target, variable_name=VariableName("message"), variable_type=StringType.name
            ),
        ]

    def test_checks_declarations_before_input_values(self, destination: OperationMeta) -> None:
        result = _parse_operation_inputs(
            make.section_parts("next"), destination, {}, workflow_vars={}, assigned_workflow_vars=set()
        )

        [error] = result.unwrap_err()
        assert isinstance(error, UndeclaredOperationInput)
        assert error.artifact_id == make.ARTIFACT_ID
        assert error.section_id == make.SECONDARY_SECTION_ID
        assert error.variable_name == VariableName("pending")

    def test_reports_invalid_workflow_input_at_the_destination(self, destination: OperationMeta) -> None:
        pending = VariableName("pending")
        workflow_vars = {pending: VariableConfig.model_validate({"type": "integer"})}
        inputs = {pending: "bad", VariableName("message"): ""}

        result = _parse_operation_inputs(
            make.section_parts("next"), destination, inputs, workflow_vars=workflow_vars, assigned_workflow_vars=set()
        )

        [error] = result.unwrap_err()
        assert isinstance(error, InvalidOperationInputValue)
        assert error.operation_id == make.SECONDARY_OPERATION_ID
        assert error.variable_name == pending
        assert error.variable_type == IntegerType.name


class TestPrepareTransition:
    def test_reports_a_missing_typed_source_even_with_a_same_named_workflow_value(self) -> None:
        output = ChildOutput(name=VariableName("report"))
        artifact = _return_artifact(source=output)
        call = artifact.get_section(SectionId("call")).unwrap()
        assert isinstance(call.meta, WorkflowCallMeta)
        [route] = call.meta.allowed_transitions
        unit = make.work_unit(operation_id=artifact_section_id(artifact.id, call.id))
        task = make.task().replace(variables=make.variables(report="caller"))

        [error] = prepare_transition(
            artifact, task, unit.visit, route, extra_sources={}, workflow_updates={}
        ).unwrap_err()

        assert isinstance(error, UnassignedTransitionSource)
        assert error.input_name == VariableName("copy")
        assert error.variable_name == output
        assert error.as_record()["variable_name"] == "child:report"
        assert error.field == "next"
        assert "child:report" in error.retry_hint
        assert "--var" not in error.retry_hint
        assert task.variables == make.variables(report="caller")

    def test_workflow_entry_uses_current_task_values_and_initializes_locals(self) -> None:
        artifact = make.transition_artifact("message", "attempt")
        task = make.task().replace(variables=make.variables(report="current"))
        route = OperationCall.model_validate({"id": "next", "inputs_from": {"message": "report"}})

        changes = prepare_transition(
            artifact,
            task,
            make.work_unit().visit,
            Transition.automatic("start", route),
            extra_sources={},
            workflow_updates={},
        ).unwrap()

        state = make.mutable_state(tasks=[task])
        state.apply_changes(changes)
        assert state.tasks[0].variables == make.variables(report="current")
        assert state.work_units[0].visit.variables == make.variables(message="current", attempt=0)

    def test_all_bindings_read_the_same_pending_values_before_assigning_inputs(self) -> None:
        artifact = make.transition_artifact("report", "message", "copy")
        task = make.task().replace(variables=make.variables(report="old"))
        unit = make.work_unit(
            operation_id=artifact_section_id(artifact.id, "start"), variables=make.variables(incoming="")
        )
        route = OperationCall.model_validate(
            {"id": "next", "inputs_from": {"report": "generated", "message": "report", "copy": "incoming"}}
        )
        updates = make.variables(report="published")

        changes = prepare_transition(
            artifact,
            task,
            unit.visit,
            Transition.automatic("goto", route),
            extra_sources=make.variables(generated="replacement"),
            workflow_updates=updates,
        ).unwrap()

        assert native_values(task.variables) == {"report": "old"}
        assert native_values(updates) == {"report": "published"}
        state = make.mutable_state(tasks=[task])
        state.apply_changes(changes)
        assert native_values(state.tasks[0].variables) == {"report": "replacement"}
        [queued] = state.work_units
        assert queued.visit.operation_id == make.SECONDARY_OPERATION_ID
        assert native_values(queued.visit.variables) == {"message": "published", "copy": "", "attempt": 0}
        assert queued.visit.variables[VariableName("attempt")].type.name == IntegerType.name

    def test_keeps_workflow_values_and_applies_defaults_to_a_fresh_visit(self) -> None:
        artifact = make.transition_artifact("report", "message", "attempt")
        task = make.task().replace(variables=make.variables(report="existing"))
        unit = make.work_unit(
            operation_id=artifact_section_id(artifact.id, "start"), variables=make.variables(incoming="private")
        )
        route = OperationCall.model_validate({"id": "next", "inputs_from": {"message": "label"}})

        changes = prepare_transition(
            artifact, task, unit.visit, Transition.automatic("goto", route), extra_sources={}, workflow_updates={}
        )

        state = make.mutable_state(tasks=[task])
        state.apply_changes(changes.unwrap())
        assert native_values(state.tasks[0].variables) == {"report": "existing"}
        assert state.tasks[0].variables[VariableName("report")].type.name == StringType.name
        assert native_values(state.work_units[0].visit.variables) == {"message": "", "attempt": 0}

    @pytest.mark.parametrize(("name", "bindings"), [("report", {}), ("message", {"message": "report"})])
    def test_does_not_restore_missing_workflow_values_from_declaration_defaults(
        self, name: str, bindings: dict[str, str]
    ) -> None:
        artifact = make.transition_artifact(name)
        task = make.task()
        unit = make.work_unit(operation_id=artifact_section_id(artifact.id, "start"))
        route = OperationCall.model_validate({"id": "next", "inputs_from": bindings})

        [error] = prepare_transition(
            artifact, task, unit.visit, Transition.automatic("goto", route), extra_sources={}, workflow_updates={}
        ).unwrap_err()

        assert isinstance(error, UnassignedTransitionSource)
        assert error.variable_name == VariableName("report")
        assert error.input_name == VariableName(name)
        assert task.variables == {}

    @pytest.mark.parametrize(("name", "bindings"), [("message", {"message": "pending"}), ("pending", {})])
    def test_reports_unassigned_explicit_and_implicit_sources(self, name: str, bindings: dict[str, str]) -> None:
        artifact = make.transition_artifact(name)
        task = make.task().replace(variables=make.variables(report="old"))
        unit = make.work_unit(
            operation_id=artifact_section_id(artifact.id, "start"), variables=make.variables(incoming="text")
        )
        route = OperationCall.model_validate({"id": "next", "inputs_from": bindings})

        result = prepare_transition(
            artifact,
            task,
            unit.visit,
            Transition.automatic("goto", route),
            extra_sources={},
            workflow_updates=make.variables(report="new"),
        )

        [error] = result.unwrap_err()
        assert isinstance(error, UnassignedTransitionSource)
        assert error.artifact_id == artifact.id
        assert error.section_id == SectionId("start")
        assert error.destination_id == route.id
        assert error.field == "goto"
        assert error.input_name == VariableName(name)
        assert error.variable_name == VariableName("pending")
        assert error.as_record()["variable_name"] == "pending"
        assert "donna continue --var pending=VALUE" in error.retry_hint
        assert native_values(task.variables) == {"report": "old"}

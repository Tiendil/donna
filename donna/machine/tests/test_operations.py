from collections import deque
from collections.abc import Iterator

import pytest
from llm_tool_cli.core.errors import EnvironmentError
from llm_tool_cli.core.result import Err
from pydantic import ValidationError
from pytest_mock import MockerFixture

from donna.domain.artifact_ids import ArtifactId, ArtifactSectionParts, artifact_section_id, split_artifact_section_id
from donna.domain.entities import VariableValue
from donna.domain.errors import InvalidVariableText
from donna.domain.ids import SectionId, VariableName
from donna.domain.variable_types import IntegerType, StringType
from donna.machine.artifacts import Artifact, ArtifactSection, AutomaticTransition, VariableConfig
from donna.machine.errors import (
    ArtifactSectionNotFound,
    InvalidOperationInputValue,
    InvalidOperationTransition,
    InvalidTransitionBinding,
    InvalidTransitionDestination,
    InvalidWorkflowInputValue,
    LocalVariableShadowsWorkflowVariable,
    MissingOperationInput,
    MissingWorkflowInput,
    MissingWorkflowOutput,
    NoActionDestinations,
    NoPendingRetry,
    PrimitiveNotAvailable,
    RunWorkflowInvalidInput,
    RunWorkflowInvalidOutput,
    RunWorkflowMissingInput,
    UnassignedTaskVariable,
    UnassignedTransitionSource,
    UndeclaredOperationInput,
    UndeclaredRetryVariable,
    UndeclaredTaskVariable,
    UnexpectedOperationInput,
    UnexpectedWorkflowInput,
    WorkflowInputTypeMismatch,
    WorkflowOutputTypeMismatch,
    WorkflowSectionNotWorkflow,
)
from donna.machine.operations import (
    FsmMode,
    OperationConfig,
    OperationMeta,
    Transition,
    VariableScopeMeta,
    WorkflowCallMeta,
    WorkflowMeta,
    _action_transitions,
    _operation_entry_changes,
    _parse_input,
    _parse_operation_inputs,
    _queue_workflow_calls,
    _resolve_action_destination,
    _transition_destination,
    _workflow_input_errors,
    _workflow_output_errors,
    get_workflow_meta,
    prepare_action_transition,
    prepare_retry_assignments,
    prepare_return_to_caller,
    prepare_transition,
    prepare_workflow_return,
    prepare_workflow_start,
    resolve_action_destinations,
    validate_artifacts,
    validate_operation_transitions,
    validate_transition,
    validate_workflow_call,
    variable_defaults,
)
from donna.machine.primitives import Primitive
from donna.machine.state import MutableState
from donna.machine.tasks import ReturnToCaller, ReturnToCli
from donna.machine.tests import make
from donna.machine.tests.helpers import MachineServices, native_values, services_scope
from donna.workspaces.tests.fixtures import default_workspace_config

__all__ = ["default_workspace_config"]


def workflow_artifact(meta: WorkflowMeta) -> Artifact:
    return make.artifact([make.artifact_section(primary=True, meta=meta)])


def section_parts(section: str, artifact_id: ArtifactId = make.ARTIFACT_ID) -> ArtifactSectionParts:
    parts = split_artifact_section_id(artifact_section_id(artifact_id, section))
    assert parts is not None
    return parts


class _SourceMeta(OperationMeta):
    extra_sources = {VariableName("generated"): StringType.name}


def transition_artifact(*inputs: str) -> Artifact:
    workflow = make.artifact_section(
        primary=True,
        meta=WorkflowMeta(
            inputs=[VariableName("requested")],
            vars={
                VariableName("requested"): VariableConfig(),
                VariableName("report"): VariableConfig(default="default"),
                VariableName("pending"): VariableConfig(),
                VariableName("price"): VariableConfig.model_validate({"type": "decimal"}),
            },
        ),
    )
    source = make.artifact_section(
        id=SectionId("start"),
        meta=_SourceMeta(
            allowed_transitions=make.goto_transitions(make.SECONDARY_SECTION_ID),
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
            allowed_transitions=[],
            inputs=[VariableName(name) for name in inputs],
            vars={
                VariableName("message"): VariableConfig(),
                VariableName("copy"): VariableConfig(),
                VariableName("attempt"): VariableConfig.model_validate({"type": "integer", "default": 0}),
            },
        ),
    )
    return make.artifact([workflow, source, destination])


class TestTransition:
    def test_automatic__keeps_the_field_destination_and_bindings(self) -> None:
        bindings = {VariableName("message"): VariableName("report")}
        route = AutomaticTransition(id=make.SECONDARY_SECTION_ID, inputs_from=bindings)

        assert Transition.automatic("next_operation_id", route) == Transition(
            destination_id=make.SECONDARY_SECTION_ID, field="next_operation_id", inputs_from=bindings
        )

    def test_model_validate__requires_explicit_input_mode(self) -> None:
        with pytest.raises(ValidationError) as caught:
            Transition.model_validate({"destination_id": "next", "field": "goto"})

        [error] = caught.value.errors()
        assert error["loc"] == ("inputs_from",)


class TestVariableScopeMeta:
    def test_provides_value__requires_a_default_or_input(self) -> None:
        supplied, defaulted, absent = map(VariableName, ("supplied", "defaulted", "absent"))
        scope = VariableScopeMeta(
            vars={supplied: VariableConfig(), defaulted: VariableConfig(default=""), absent: VariableConfig()},
            inputs=[supplied],
        )

        assert scope.provides_value(supplied)
        assert scope.provides_value(defaulted)
        assert not scope.provides_value(absent)

    def test_bindings_to_check__only_includes_explicit_bindings(self) -> None:
        report, message = VariableName("report"), VariableName("message")
        scope = VariableScopeMeta(vars={report: VariableConfig()})
        bindings = {message: report}

        assert scope.bindings_to_check([report, message], bindings) == {message: report}

    def test_local_values__ignores_declarations_and_visit_values(self) -> None:
        scope = VariableScopeMeta(vars={VariableName("label"): VariableConfig(default="default")})

        assert scope.local_values(make.variables(label="current")) == {}


class TestWorkflowMeta:
    def test_required_inputs__skips_defaults_and_private_variables_in_contract_order(self) -> None:
        x, y, z, private = map(VariableName, ("x", "y", "z", "private"))
        count = VariableConfig.model_validate({"type": "integer"})
        text = VariableConfig()
        meta = WorkflowMeta(
            vars={x: text, y: VariableConfig(default=""), z: count, private: VariableConfig()},
            inputs=[z, y, x],
        )

        assert list(meta.required_inputs()) == [(z, count), (x, text)]

    def test_bindings_to_check__adds_implicit_workflow_reads_without_changing_explicit_bindings(self) -> None:
        report, summary = VariableName("report"), VariableName("summary")
        workflow = WorkflowMeta(vars={report: VariableConfig(), summary: VariableConfig()})
        explicit = {summary: report}

        bindings = workflow.bindings_to_check([report, summary, VariableName("local")], explicit)

        assert bindings == {report: report, summary: report}
        assert explicit == {summary: report}

    def test_output_declarations__yields_only_outputs_in_contract_order(self) -> None:
        x, y, z = map(VariableName, "xyz")
        label = VariableConfig(description="Label")
        count = VariableConfig.model_validate({"type": "integer"})
        workflow = WorkflowMeta(vars={x: label, y: VariableConfig(), z: count}, outputs=[z, x])

        assert list(workflow.output_declarations()) == [(z, count), (x, label)]

    def test_output_declarations__omitted_outputs_yield_nothing(self) -> None:
        workflow = WorkflowMeta(vars={VariableName("x"): VariableConfig()})

        assert list(workflow.output_declarations()) == []

    def test_collect_outputs__no_outputs_returns_an_empty_mapping(self) -> None:
        assert WorkflowMeta().collect_outputs(make.PRIMARY_OPERATION_ID, {}).unwrap() == {}

    def test_collect_outputs__selects_current_values_in_contract_order(self) -> None:
        x, y, z = map(VariableName, "xyz")
        workflow = WorkflowMeta(
            vars={x: VariableConfig(default="original"), y: VariableConfig(), z: VariableConfig()}, outputs=[z, x]
        )
        values = make.variables(x="", y="private", z="current")

        outputs = workflow.collect_outputs(make.PRIMARY_OPERATION_ID, values).unwrap()

        assert list(outputs.items()) == [(z, make.variable("current")), (x, make.variable(""))]

    def test_collect_outputs__reports_all_invalid_outputs_in_contract_order(self) -> None:
        x, y, z = map(VariableName, "xyz")
        workflow_id = make.PRIMARY_OPERATION_ID
        workflow = WorkflowMeta(vars={name: VariableConfig() for name in (x, y, z)}, outputs=[z, x, y])
        values = make.variables(x="ready", y=1)

        assert workflow.collect_outputs(workflow_id, values).unwrap_err() == [
            MissingWorkflowOutput(workflow_id=workflow_id, variable_name=z, variable_type=StringType.name),
            WorkflowOutputTypeMismatch(
                workflow_id=workflow_id,
                variable_name=y,
                variable_type=StringType.name,
                actual_type=IntegerType.name,
            ),
        ]


class TestOperationMeta:
    def test_validate_variables__accepts_inputs_from_both_scopes(self) -> None:
        x, y = VariableName("x"), VariableName("y")
        operation = OperationMeta(allowed_transitions=[], vars={x: VariableConfig()}, inputs=[x, y])

        assert operation.validate_variables(make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, {y: VariableConfig()}).is_ok()

    def test_validate_variables__reports_shadowing_before_undeclared_inputs(self) -> None:
        x, y = VariableName("x"), VariableName("y")
        operation = OperationMeta(allowed_transitions=[], vars={x: VariableConfig()}, inputs=[y])

        result = operation.validate_variables(make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, {x: VariableConfig()})

        [error] = result.unwrap_err()
        assert isinstance(error, LocalVariableShadowsWorkflowVariable)
        assert error.variable_name == x

    def test_validate_variables__propagates_the_input_error(self) -> None:
        x = VariableName("x")
        operation = OperationMeta(allowed_transitions=[], inputs=[x])

        [error] = operation.validate_variables(make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, {}).unwrap_err()

        assert isinstance(error, UndeclaredOperationInput)
        assert error.variable_name == x

    def test_validate_variables__does_not_check_the_operation_body(self) -> None:
        operation = OperationMeta(allowed_transitions=[], referenced_variables=[VariableName("missing")])

        assert operation.validate_variables(make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, {}).is_ok()

    def test_validate_no_variable_shadowing__accepts_distinct_names_without_checking_inputs(self) -> None:
        x, y = VariableName("x"), VariableName("y")
        operation = OperationMeta(allowed_transitions=[], vars={x: VariableConfig()}, inputs=[VariableName("z")])
        workflow_vars = {y: VariableConfig()}

        result = operation._validate_no_variable_shadowing(make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, workflow_vars)

        assert result.is_ok()

    def test_validate_no_variable_shadowing__rejects_shadowing_even_for_private_locals(self) -> None:
        x = VariableName("x")
        operation = OperationMeta(allowed_transitions=[], vars={x: VariableConfig()})
        workflow_vars = {x: VariableConfig()}

        result = operation._validate_no_variable_shadowing(make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, workflow_vars)

        assert result.unwrap_err() == [
            LocalVariableShadowsWorkflowVariable(
                artifact_id=make.ARTIFACT_ID, section_id=make.SECONDARY_SECTION_ID, variable_name=x
            )
        ]

    def test_validate_input_declarations__accepts_inputs_from_both_scopes(self) -> None:
        x, y = VariableName("x"), VariableName("y")
        operation = OperationMeta(allowed_transitions=[], vars={x: VariableConfig()}, inputs=[x, y])
        workflow_vars = {y: VariableConfig()}

        result = operation._validate_input_declarations(make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, workflow_vars)

        assert result.is_ok()

    def test_validate_input_declarations__reports_the_first_undeclared_input(self) -> None:
        x = VariableName("x")
        operation = OperationMeta(allowed_transitions=[], inputs=[x, VariableName("y")])

        result = operation._validate_input_declarations(make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, {})

        assert result.unwrap_err() == [
            UndeclaredOperationInput(
                artifact_id=make.ARTIFACT_ID, section_id=make.SECONDARY_SECTION_ID, variable_name=x
            )
        ]

    def test_validate_body_references__accepts_unassigned_names_outside_inputs(self) -> None:
        x, y = VariableName("x"), VariableName("y")
        operation = OperationMeta(allowed_transitions=[], vars={x: VariableConfig()}, referenced_variables=[x, y])
        workflow_vars = {y: VariableConfig()}

        result = operation.validate_body_references(make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, workflow_vars)

        assert result.is_ok()

    def test_validate_body_references__reports_the_first_undeclared_name_case_sensitively(self) -> None:
        x, other = VariableName("x"), VariableName("X")
        operation = OperationMeta(
            allowed_transitions=[], vars={x: VariableConfig()}, referenced_variables=[x, other, VariableName("y")]
        )

        result = operation.validate_body_references(make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, {})

        assert result.unwrap_err() == [
            UndeclaredTaskVariable(
                artifact_id=make.ARTIFACT_ID, section_id=make.SECONDARY_SECTION_ID, variable_name=other
            )
        ]

    def test_validate_visit__requires_only_referenced_values_from_either_scope(self) -> None:
        x, y, z = map(VariableName, "xyz")
        operation = OperationMeta(
            allowed_transitions=[], vars={x: VariableConfig(), z: VariableConfig()}, referenced_variables=[x, y]
        )
        task = make.task().replace(variables=make.variables(y=""))
        visit = make.work_unit(operation_id=make.SECONDARY_OPERATION_ID, variables=make.variables(x="local")).visit

        assert operation.validate_visit(task, visit).is_ok()

    def test_validate_visit__reports_the_first_missing_value_in_body_order(self) -> None:
        x, y, z = map(VariableName, "xyz")
        operation = OperationMeta(allowed_transitions=[], referenced_variables=[x, z, y])
        task = make.task().replace(variables=make.variables(x=0))
        visit = make.work_unit(operation_id=make.SECONDARY_OPERATION_ID).visit

        result = operation.validate_visit(task, visit)

        assert result.unwrap_err() == [UnassignedTaskVariable(operation_id=visit.operation_id, variable_name=z)]

    def test_local_values__visit_overrides_defaults_without_changing_the_visit(self) -> None:
        operation = OperationMeta(
            allowed_transitions=[],
            vars={
                VariableName("label"): VariableConfig(default="default"),
                VariableName("suffix"): VariableConfig(default="!"),
            },
        )
        visit = make.variables(label="")

        assert operation.local_values(visit) == make.variables(label="", suffix="!")
        assert visit == make.variables(label="")

    def test_requires_assignment__uses_only_local_defaults_and_assigned_workflow_values(self) -> None:
        artifact = transition_artifact("message", "attempt", "pending", "requested")
        destination = artifact.get_section(make.SECONDARY_SECTION_ID).unwrap().meta
        assert isinstance(destination, OperationMeta)
        assigned = {VariableName("requested")}

        assert destination.requires_assignment(VariableName("message"), assigned)
        assert not destination.requires_assignment(VariableName("attempt"), assigned)
        assert destination.requires_assignment(VariableName("pending"), assigned)
        assert not destination.requires_assignment(VariableName("requested"), assigned)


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


class TestVariableDefaults:
    def test_includes_typed_zero_and_empty_text_but_omits_unassigned_names(self) -> None:
        defaults = variable_defaults(
            {
                VariableName("label"): VariableConfig(default=""),
                VariableName("attempt"): VariableConfig.model_validate({"type": "integer", "default": 0}),
                VariableName("missing"): VariableConfig(),
            }
        )

        assert defaults == make.variables(label="", attempt=0)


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


class TestGetWorkflowMeta:
    def test_returns_the_primary_workflow_metadata(self) -> None:
        meta = WorkflowMeta(vars={VariableName("x"): VariableConfig(default="value")})
        section = make.artifact_section(primary=True, meta=meta)

        assert get_workflow_meta(section).unwrap() == meta

    @pytest.mark.parametrize(
        "section",
        [make.artifact_section(primary=False, meta=WorkflowMeta()), make.artifact_section(primary=True)],
        ids=["non-primary", "no-workflow-metadata"],
    )
    def test_rejects_sections_that_do_not_define_a_workflow(self, section: ArtifactSection) -> None:
        assert get_workflow_meta(section).unwrap_err() == [
            WorkflowSectionNotWorkflow(artifact_id=section.artifact_id, section_id=section.id)
        ]


_CHILD_ID = ArtifactId("@/workflows/child.donna.md")


def _call(
    name: str,
    owner: ArtifactId = make.ARTIFACT_ID,
    *,
    outputs_to: dict[str, str],
    inputs_from: dict[str, str] | None = None,
    next_inputs_from: dict[str, str] | None = None,
) -> ArtifactSection:
    route = AutomaticTransition.model_validate({"id": "next", "inputs_from": next_inputs_from or {}})
    meta = WorkflowCallMeta(
        workflow_id=_CHILD_ID,
        inputs_from={VariableName(key): VariableName(value) for key, value in (inputs_from or {}).items()},
        outputs_to={VariableName(key): VariableName(value) for key, value in outputs_to.items()},
        vars={VariableName("local"): VariableConfig(), VariableName("label"): VariableConfig(default="default")},
        allowed_transitions=[Transition.automatic("next_operation_id", route)],
    )
    return make.artifact_section(id=SectionId(name), artifact_id=owner, meta=meta)


def _child(meta: WorkflowMeta | None, *operations: ArtifactSection) -> Artifact:
    primary = make.artifact_section(artifact_id=_CHILD_ID, primary=True, meta=meta)
    return Artifact(id=_CHILD_ID, sections=[primary, *operations])


class TestWorkflowCallMeta:
    @pytest.mark.parametrize(
        "routes",
        [
            [],
            [
                Transition(destination_id=SectionId("next"), field="then", inputs_from={}),
                Transition(destination_id=SectionId("other"), field="otherwise", inputs_from={}),
            ],
            [Transition(destination_id=SectionId("next"), field="then", inputs_from=None)],
        ],
        ids=["empty", "multiple", "external"],
    )
    def test_validate_continuation__requires_one_automatic_route(self, routes: list[Transition]) -> None:
        with pytest.raises(ValidationError) as caught:
            WorkflowCallMeta(workflow_id=_CHILD_ID, inputs_from={}, outputs_to={}, allowed_transitions=routes)

        [error] = caught.value.errors()
        assert error["loc"] == ("allowed_transitions",)

    def test_can_supply_child_input__accepts_workflow_values_and_initialized_locals_only(self) -> None:
        local = VariableName("local")
        call = _call("call", outputs_to={"result": "local"}).meta
        assert isinstance(call, WorkflowCallMeta)

        assert call.can_supply_child_input(VariableName("workflow_value"))
        assert call.can_supply_child_input(VariableName("label"))
        assert not call.can_supply_child_input(local)
        assert call.replace(inputs=[local]).can_supply_child_input(local)

    def test_provides_value__includes_mapped_locals_without_inputs_or_defaults(self) -> None:
        local = VariableName("local")
        mapped = _call("call", outputs_to={"result": "local"}).meta
        ignored = _call("call", outputs_to={}).meta
        assert isinstance(mapped, WorkflowCallMeta)
        assert isinstance(ignored, WorkflowCallMeta)

        assert mapped.provides_value(local)
        assert mapped.provides_value(VariableName("label"))
        assert not ignored.provides_value(local)


class TestWorkflowOutputErrors:
    @pytest.mark.parametrize(
        ("bindings", "invalid"),
        [
            ({"missing": "result"}, "missing"),
            ({"x": "unknown"}, "x"),
            ({"x": "count"}, "x"),
            ({"x": "local", "y": "local"}, "y"),
            ({"x": "result", "y": "result"}, "y"),
        ],
    )
    def test_identifies_invalid_output_and_target(self, bindings: dict[str, str], invalid: str) -> None:
        call = _call("call", outputs_to=bindings)
        output_types = {VariableName(key): StringType.name for key in ("x", "y")}
        variables = {
            VariableName("result"): VariableConfig(),
            VariableName("count"): VariableConfig.model_validate({"type": "integer"}),
        }

        [error] = _workflow_output_errors(call, variables, output_types)

        assert isinstance(error, RunWorkflowInvalidOutput)
        assert error.artifact_id == make.ARTIFACT_ID
        assert error.section_id == call.id
        assert error.workflow_id == _CHILD_ID
        assert error.output_name == invalid
        assert error.variable_name == bindings[invalid]
        assert error.reason


class TestWorkflowInputErrors:
    def test_accepts_a_local_default_and_an_unassigned_workflow_variable(self) -> None:
        x, y = VariableName("x"), VariableName("y")
        call = _call("call", inputs_from={"x": "label", "y": "pending"}, outputs_to={})
        child = WorkflowMeta(vars={x: VariableConfig(), y: VariableConfig()}, inputs=[x, y])

        assert list(_workflow_input_errors(call, {VariableName("pending"): VariableConfig()}, child)) == []

    @pytest.mark.parametrize(
        ("name", "source"),
        [("private", "label"), ("unknown", "label"), ("x", "missing"), ("x", "count"), ("x", "local")],
    )
    def test_rejects_invalid_input_bindings_even_with_a_future_child_result(self, name: str, source: str) -> None:
        x = VariableName("x")
        call = _call("call", inputs_from={name: source}, outputs_to={"x": "local"})
        variables = {VariableName("count"): VariableConfig.model_validate({"type": "integer"})}
        declarations = {x: VariableConfig(default=""), VariableName("private"): VariableConfig()}
        child = WorkflowMeta(vars=declarations, inputs=[x], outputs=[x])

        [error] = _workflow_input_errors(call, variables, child)

        assert isinstance(error, RunWorkflowInvalidInput)
        assert error.artifact_id == make.ARTIFACT_ID
        assert error.section_id == call.id
        assert error.workflow_id == _CHILD_ID
        assert error.input_name == name
        assert error.variable_name == source
        assert error.reason


class TestValidateWorkflowCall:
    def test_accepts_repeated_sources_for_required_child_inputs(self) -> None:
        x, y = VariableName("x"), VariableName("y")
        call = _call("call", inputs_from={"x": "label", "y": "label"}, outputs_to={})
        caller = make.artifact([make.artifact_section(primary=True, meta=WorkflowMeta()), call])
        child = _child(WorkflowMeta(vars={x: VariableConfig(), y: VariableConfig()}, inputs=[x, y]))

        assert validate_workflow_call(caller, call, child).is_ok()

    def test_reports_only_unbound_required_inputs(self) -> None:
        x, y, z = map(VariableName, "xyz")
        call = _call("call", inputs_from={"x": "label"}, outputs_to={})
        caller = make.artifact([make.artifact_section(primary=True, meta=WorkflowMeta()), call])
        variables = {x: VariableConfig(), y: VariableConfig(), z: VariableConfig(default="")}
        child = _child(WorkflowMeta(vars=variables, inputs=[x, y, z]))

        [error] = validate_workflow_call(caller, call, child).unwrap_err()

        assert isinstance(error, RunWorkflowMissingInput)
        assert error.variable_name == y

    def test_accepts_selected_outputs_into_both_scopes_with_only_defaulted_child_inputs(self) -> None:
        x, y, z = map(VariableName, "xyz")
        call = _call("call", outputs_to={"x": "local", "y": "result"})
        parent = WorkflowMeta(vars={VariableName("result"): VariableConfig()})
        caller = make.artifact([make.artifact_section(primary=True, meta=parent), call])
        child = _child(
            WorkflowMeta(vars={key: VariableConfig(default="") for key in (x, y, z)}, inputs=[x], outputs=[x, y, z])
        )

        assert validate_workflow_call(caller, call, child).is_ok()

    def test_rejects_a_declared_variable_outside_the_child_output_list(self) -> None:
        call = _call("call", outputs_to={"private": "local"})
        caller = make.artifact([make.artifact_section(primary=True, meta=WorkflowMeta()), call])
        child = _child(WorkflowMeta(vars={VariableName("private"): VariableConfig(default="private")}))

        [error] = validate_workflow_call(caller, call, child).unwrap_err()

        assert isinstance(error, RunWorkflowInvalidOutput)
        assert error.output_name == "private"
        assert error.variable_name == "local"

    def test_rejects_non_workflow_primary_section(self) -> None:
        child = _child(None)
        call = _call("call", outputs_to={})
        caller = make.artifact([make.artifact_section(primary=True, meta=WorkflowMeta()), call])

        assert validate_workflow_call(caller, call, child).unwrap_err() == [
            WorkflowSectionNotWorkflow(artifact_id=child.id, section_id=make.PRIMARY_SECTION_ID)
        ]


class TestQueueWorkflowCalls:
    def test_propagates_child_lookup_failure_without_queueing_an_artifact(self) -> None:
        failure = EnvironmentError(code="unavailable", message="Cannot load workflow")
        pending: deque[Artifact] = deque()

        with services_scope(MachineServices(artifact_error=[failure])):
            result = _queue_workflow_calls(make.artifact([_call("call", outputs_to={})]), pending)

        assert result.unwrap_err() == [failure]
        assert not pending


class TestValidateArtifacts:
    def test_checks_every_call_and_visits_a_shared_recursive_child_once_even_after_input_errors(self) -> None:
        x = VariableName("x")
        required = WorkflowMeta(vars={x: VariableConfig()}, inputs=[x])
        first = _call("first", outputs_to={})
        second = _call("second", outputs_to={})
        recursive = _call("again", _CHILD_ID, outputs_to={})
        caller = make.artifact([make.artifact_section(primary=True, meta=WorkflowMeta()), first, second])
        child = _child(required, recursive)

        with services_scope(MachineServices(artifact=child, primitive=Primitive())):
            result = validate_artifacts([caller])

        assert result.unwrap_err() == [
            RunWorkflowMissingInput(
                artifact_id=section.artifact_id,
                section_id=section.id,
                workflow_id=_CHILD_ID,
                variable_name=x,
                variable_type=StringType.name,
            )
            for section in (first, second, recursive)
        ]


def _return_artifact(*, source: str = "local") -> Artifact:
    call = _call("call", outputs_to={"summary": "report", "text": "local"}, next_inputs_from={"copy": source})
    workflow = WorkflowMeta(vars={VariableName(key): VariableConfig() for key in ("report", "pending")})
    destination = OperationMeta(
        allowed_transitions=[],
        vars={VariableName("copy"): VariableConfig(default="fallback")},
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
    def test_counts_mapped_outputs_for_implicit_and_explicit_inputs(self) -> None:
        artifact = _return_artifact()
        call = artifact.get_section(SectionId("call")).unwrap()
        task = make.task()
        unit = make.work_unit(operation_id=artifact_section_id(artifact.id, call.id))

        target = prepare_return_to_caller(artifact, call, task, unit.visit).unwrap()

        assert target.caller == unit.visit
        assert target.outputs_to == {"summary": "report", "text": "local"}
        assert target.next_operation_id.inputs_from == {"copy": "local"}
        assert task.variables == unit.visit.variables == {}

    def test_unassigned_explicit_source_fails_even_with_a_destination_default(self) -> None:
        artifact = _return_artifact(source="pending")
        call = artifact.get_section(SectionId("call")).unwrap()
        unit = make.work_unit(operation_id=artifact_section_id(artifact.id, call.id))

        [error] = prepare_return_to_caller(artifact, call, make.task(), unit.visit).unwrap_err()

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
            outputs_to={VariableName("summary"): VariableName("report")},
            next_operation_id=AutomaticTransition.model_validate({"id": "next", "inputs_from": {"copy": "local"}}),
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
            outputs_to={VariableName("text"): VariableName("report")},
            next_operation_id=AutomaticTransition.model_validate(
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

    def test_failure_to_reload_the_caller_preserves_the_original_error(self) -> None:
        failure = EnvironmentError(code="unavailable", message="Cannot load caller")
        unit = make.work_unit(operation_id=artifact_section_id(make.ARTIFACT_ID, "call"))
        target = ReturnToCaller(
            caller=unit.visit, outputs_to={}, next_operation_id=AutomaticTransition.model_validate("next")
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
        artifact = workflow_artifact(WorkflowMeta(vars={x: VariableConfig()}, inputs=[x]))

        assert prepare_workflow_start(artifact, {}).unwrap_err() == [failure]
        assert machine_context.output.journal_records == []

    @pytest.mark.usefixtures("default_workspace_config")
    def test_uses_cached_defaults_and_title_on_application(self, machine_context: MachineServices) -> None:
        x = VariableName("x")
        workflow = WorkflowMeta(
            vars={
                x: VariableConfig(default="original"),
                VariableName("y"): VariableConfig.model_validate({"type": "integer", "default": 0}),
                VariableName("z"): VariableConfig(),
            },
            inputs=[x],
        )
        cached = workflow.replace(vars={**workflow.vars, x: VariableConfig(default="")})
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
                y: VariableConfig(default="default"),
                z: VariableConfig(default="private"),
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
        workflow = WorkflowMeta(vars={x: VariableConfig()}, inputs=[x])

        [error] = prepare_workflow_start(workflow_artifact(workflow), {}).unwrap_err()

        assert isinstance(error, MissingWorkflowInput)
        assert error.variable_name == x
        assert error.variable_type == StringType.name

    def test_reports_unexpected_names_in_caller_order_then_missing_inputs_in_contract_order(self) -> None:
        w, x, y, z = map(VariableName, "wxyz")
        workflow = WorkflowMeta(vars={x: VariableConfig(), y: VariableConfig()}, inputs=[y, x])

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
        workflow = WorkflowMeta(vars={x: VariableConfig()}, outputs=[x])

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


class TestValidateTransition:
    @pytest.mark.parametrize("scope", ["operation", "workflow"])
    def test_rejects_an_extra_source_that_shares_a_variable_name(self, scope: str) -> None:
        name = VariableName("generated")
        declarations = {name: VariableConfig(default="ready")}
        route = Transition(
            destination_id=make.SECONDARY_SECTION_ID, field="then", inputs_from={VariableName("message"): name}
        )
        workflow = make.artifact_section(
            primary=True, meta=WorkflowMeta(vars=declarations if scope == "workflow" else {})
        )
        source = make.artifact_section(
            id=SectionId("start"),
            meta=_SourceMeta(allowed_transitions=[route], vars=declarations if scope == "operation" else {}),
        )
        destination = transition_artifact("message").get_section(route.destination_id).unwrap()
        artifact = make.artifact([workflow, source, destination])

        [error] = validate_transition(artifact, source, route).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.section_id == source.id
        assert error.field == route.field
        assert error.destination_id == destination.id
        assert error.input_name == VariableName("message")

    def test_workflow_entry_accepts_inputs_and_defaults_before_values_are_known(self) -> None:
        artifact = transition_artifact("message", "pending", "requested", "report")
        route = AutomaticTransition.model_validate(
            {"id": "next", "inputs_from": {"message": "requested", "pending": "report"}}
        )

        result = validate_transition(
            artifact, artifact.primary_section().unwrap(), Transition.automatic("start_operation_id", route)
        )

        assert result.is_ok()

    @pytest.mark.parametrize(
        ("name", "bindings"),
        [
            ("message", {"message": "pending"}),
            ("pending", {}),
            ("message", {}),
            ("message", {"message": "incoming"}),
            ("attempt", {"attempt": "requested"}),
        ],
    )
    def test_workflow_entry_rejects_unavailable_or_incompatible_inputs(
        self, name: str, bindings: dict[str, str]
    ) -> None:
        artifact = transition_artifact(name)
        route = AutomaticTransition.model_validate({"id": "next", "inputs_from": bindings})

        [error] = validate_transition(
            artifact, artifact.primary_section().unwrap(), Transition.automatic("start_operation_id", route)
        ).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.section_id == make.PRIMARY_SECTION_ID
        assert error.field == "start_operation_id"
        assert error.destination_id == make.SECONDARY_SECTION_ID
        assert error.input_name == VariableName(name)

    @pytest.mark.parametrize("destination", ["missing", "workflow"])
    def test_requires_an_operation_in_the_artifact(self, destination: str) -> None:
        artifact = transition_artifact()
        source = artifact.get_section(SectionId("start")).unwrap()
        transition = Transition(destination_id=SectionId(destination), field="goto_on_code.124", inputs_from={})

        [error] = validate_transition(artifact, source, transition).unwrap_err()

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

        result = validate_transition(artifact, source, Transition.automatic("goto", route))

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

        [error] = validate_transition(artifact, source, Transition.automatic("goto", route)).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.artifact_id == artifact.id
        assert error.section_id == source.id
        assert error.destination_id == route.id
        assert error.field == "goto"
        assert error.input_name == VariableName(invalid)
        assert error.reason


class TestValidateOperationTransitions:
    def test_only_external_transitions_can_defer_a_required_local_input(self) -> None:
        primary, source, destination = transition_artifact("message").sections
        external = Transition(destination_id=make.SECONDARY_SECTION_ID, field="choose", inputs_from=None)
        automatic = Transition(destination_id=make.SECONDARY_SECTION_ID, field="on_timeout", inputs_from={})
        source = source.replace(meta=OperationMeta(allowed_transitions=[external, automatic]))
        artifact = make.artifact([primary, source, destination])

        [error] = validate_operation_transitions(artifact, source).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.section_id == source.id
        assert error.field == "on_timeout"
        assert error.destination_id == make.SECONDARY_SECTION_ID
        assert error.input_name == VariableName("message")


class TestOperationEntryChanges:
    def test_splits_assignments_by_owner_and_adds_defaults_for_other_locals(self) -> None:
        artifact = transition_artifact("message", "pending")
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
        primary, source, target = transition_artifact().sections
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
        artifact = transition_artifact("report", "attempt")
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
        with services_scope(MachineServices(artifact=transition_artifact())):
            result = prepare_retry_assignments(unit, {VariableName("pending"): "value"})

        assert result.unwrap_err() == [NoPendingRetry()]

    def test_updates_only_supplied_variables_in_their_declared_scopes(self) -> None:
        artifact = transition_artifact("message")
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

        with services_scope(MachineServices(artifact=transition_artifact())):
            changes = prepare_retry_assignments(unit, {VariableName("pending"): "value"}).unwrap()

        state.apply_changes(changes)
        assert state.tasks[0].variables == make.variables(pending="value")
        assert state.work_units[0].visit.variables == {}

    @pytest.mark.parametrize(("section", "name"), [("workflow", "attempt"), ("next", "incoming"), ("next", "unknown")])
    def test_rejects_names_outside_the_failed_visit(self, section: str, name: str) -> None:
        unit = make.work_unit(operation_id=section_parts(section).full_id).replace(awaiting_retry=True)

        with services_scope(MachineServices(artifact=transition_artifact())):
            result = prepare_retry_assignments(unit, {VariableName(name): "1"})

        assert result.unwrap_err() == [
            UndeclaredRetryVariable(operation_id=unit.visit.operation_id, variable_name=VariableName(name))
        ]

    def test_checks_a_local_override_against_its_declared_type_before_changing_any_value(self) -> None:
        unit = make.work_unit(operation_id=make.SECONDARY_OPERATION_ID).replace(awaiting_retry=True)
        assignments = {VariableName("copy"): "first", VariableName("attempt"): "invalid"}

        with services_scope(MachineServices(artifact=transition_artifact())):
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


class TestActionTransitions:
    def test_keeps_the_first_external_route_for_a_repeated_destination(self) -> None:
        target = make.SECONDARY_SECTION_ID
        automatic = Transition(destination_id=target, field="on_timeout", inputs_from={})
        first = Transition(destination_id=target, field="choose", inputs_from=None)
        repeated = Transition(destination_id=target, field="retry", inputs_from=None)
        section = make.artifact_section(meta=OperationMeta(allowed_transitions=[automatic, first, repeated]))

        assert _action_transitions(section) == {target: first}


class TestResolveActionDestination:
    def test_returns_the_allowed_operation_metadata(self) -> None:
        artifact = transition_artifact("message")
        target = section_parts("next")

        result = _resolve_action_destination(artifact, section_parts("start"), target)

        assert result.unwrap() == artifact.get_section(target.section_id).unwrap().meta

    @pytest.mark.parametrize(
        ("source", "target"),
        [
            (section_parts("start"), section_parts("next", ArtifactId("@/workflows/other.donna.md"))),
            (section_parts("workflow"), section_parts("next")),
            (section_parts("start"), section_parts("start")),
        ],
        ids=["other-artifact", "non-operation-source", "disallowed-target"],
    )
    def test_rejects_an_invalid_transition(self, source: ArtifactSectionParts, target: ArtifactSectionParts) -> None:
        result = _resolve_action_destination(transition_artifact(), source, target)

        assert result.unwrap_err() == [
            InvalidOperationTransition(operation_id=source.full_id, next_operation_id=target.full_id)
        ]

    def test_propagates_missing_source_section(self) -> None:
        primary, _, target = transition_artifact().sections
        artifact = make.artifact([primary, target])

        result = _resolve_action_destination(artifact, section_parts("start"), section_parts("next"))

        assert result.unwrap_err() == [ArtifactSectionNotFound(artifact_id=artifact.id, section_id=SectionId("start"))]

    def test_reports_the_field_of_a_missing_external_destination(self) -> None:
        primary, source, target = transition_artifact().sections
        route = Transition(destination_id=target.id, field="choose", inputs_from=None)
        source = source.replace(meta=OperationMeta(allowed_transitions=[route]))
        artifact = make.artifact([primary, source])

        result = _resolve_action_destination(artifact, section_parts("start"), section_parts("next"))

        assert result.unwrap_err() == [
            InvalidTransitionDestination(
                artifact_id=artifact.id, section_id=source.id, field="choose", destination_id=target.id
            )
        ]


class TestTransitionDestination:
    def test_returns_the_destinations_contract(self) -> None:
        artifact = transition_artifact("message")
        destination = make.SECONDARY_SECTION_ID

        route = Transition(destination_id=destination, field="goto", inputs_from=None)
        result = _transition_destination(artifact, SectionId("start"), route)

        assert result.unwrap() == artifact.get_section(destination).unwrap().meta

    @pytest.mark.parametrize("target", ["missing", "workflow"])
    def test_identifies_the_source_of_an_invalid_destination(self, target: str) -> None:
        artifact = transition_artifact()
        route = Transition(destination_id=SectionId(target), field="on_timeout", inputs_from={})

        result = _transition_destination(artifact, SectionId("start"), route)

        [error] = result.unwrap_err()
        assert isinstance(error, InvalidTransitionDestination)
        assert error.artifact_id == make.ARTIFACT_ID
        assert error.section_id == SectionId("start")
        assert error.destination_id == SectionId(target)
        assert error.field == "on_timeout"


class TestResolveActionDestinations:
    def test_returns_workflow_declarations_and_only_external_destinations_in_order(self) -> None:
        artifact = transition_artifact("report", "attempt")
        primary, source, target = artifact.sections
        assert isinstance(primary.meta, WorkflowMeta)
        second = make.artifact_section(id=SectionId("after"), meta=OperationMeta(allowed_transitions=[]))
        automatic = make.artifact_section(id=SectionId("auto"), meta=OperationMeta(allowed_transitions=[]))
        transitions = [
            Transition(destination_id=target.id, field="choose", inputs_from=None),
            Transition(destination_id=automatic.id, field="goto", inputs_from={}),
            Transition(destination_id=second.id, field="goto", inputs_from=None),
        ]
        source = source.replace(meta=OperationMeta(allowed_transitions=transitions))
        workflow = make.artifact([primary, source, second, automatic, target])

        with services_scope(MachineServices(artifact=workflow)):
            declarations, destinations = resolve_action_destinations(section_parts("start").full_id).unwrap()

        assert declarations == primary.meta.vars
        assert list(destinations.items()) == [
            (make.SECONDARY_OPERATION_ID, target.meta),
            (artifact_section_id(artifact.id, second.id), second.meta),
        ]

    def test_propagates_view_lookup_failure_for_the_issuing_workflow(self) -> None:
        failure = EnvironmentError(code="unavailable", message="Cannot load workflow")
        artifact_id = ArtifactId("@/workflows/other.donna.md")
        services = MachineServices(artifact_error=[failure])

        with services_scope(services):
            result = resolve_action_destinations(artifact_section_id(artifact_id, "start"))

        assert services.artifacts.viewed == [artifact_id]
        assert result.unwrap_err() == [failure]

    @pytest.mark.parametrize("name", ["workflow", "next"])
    def test_rejects_source_without_available_destinations(self, name: str) -> None:
        artifact = transition_artifact()

        with services_scope(MachineServices(artifact=artifact)):
            result = resolve_action_destinations(artifact_section_id(artifact.id, name))

        assert result.unwrap_err() == [NoActionDestinations(artifact_id=artifact.id, section_id=SectionId(name))]

    def test_rejects_source_with_only_automatic_destinations(self) -> None:
        primary, source, target = transition_artifact().sections
        route = Transition(destination_id=target.id, field="next_operation_id", inputs_from={})
        artifact = make.artifact([primary, source.replace(meta=OperationMeta(allowed_transitions=[route])), target])

        with services_scope(MachineServices(artifact=artifact)):
            result = resolve_action_destinations(section_parts("start").full_id)

        assert result.unwrap_err() == [NoActionDestinations(artifact_id=artifact.id, section_id=source.id)]

    def test_propagates_missing_source(self) -> None:
        primary, _, target = transition_artifact().sections
        artifact = make.artifact([primary, target])

        with services_scope(MachineServices(artifact=artifact)):
            result = resolve_action_destinations(section_parts("start").full_id)

        assert result.unwrap_err() == [ArtifactSectionNotFound(artifact_id=artifact.id, section_id=SectionId("start"))]

    def test_reports_missing_destination_with_the_external_field(self) -> None:
        primary, source, target = transition_artifact().sections
        route = Transition(destination_id=target.id, field="choose", inputs_from=None)
        source = source.replace(meta=OperationMeta(allowed_transitions=[route]))
        artifact = make.artifact([primary, source])

        with services_scope(MachineServices(artifact=artifact)):
            result = resolve_action_destinations(section_parts("start").full_id)

        assert result.unwrap_err() == [
            InvalidTransitionDestination(
                artifact_id=artifact.id, section_id=source.id, field="choose", destination_id=target.id
            )
        ]

    def test_validates_inputs_against_the_workflow_and_destination_declarations(self) -> None:
        artifact = transition_artifact("report", "incoming")

        with services_scope(MachineServices(artifact=artifact)):
            result = resolve_action_destinations(section_parts("start").full_id)

        assert result.unwrap_err() == [
            UndeclaredOperationInput(
                artifact_id=artifact.id, section_id=make.SECONDARY_SECTION_ID, variable_name=VariableName("incoming")
            )
        ]


class TestParseOperationInputs:
    @pytest.fixture
    def destination(self) -> OperationMeta:
        artifact = transition_artifact("pending", "message", "attempt")
        destination = artifact.get_section(make.SECONDARY_SECTION_ID).unwrap().meta
        assert isinstance(destination, OperationMeta)
        return destination

    def test_only_parses_explicit_inputs(self, destination: OperationMeta) -> None:
        pending = VariableName("pending")
        inputs = {VariableName("message"): " a=b ", VariableName("attempt"): "+0051"}
        workflow_vars = {pending: VariableConfig()}

        result = _parse_operation_inputs(
            section_parts("next"), destination, inputs, workflow_vars=workflow_vars, assigned_workflow_vars={pending}
        )

        assert result.unwrap() == make.variables(message=" a=b ", attempt=51)

    def test_reports_unexpected_names_in_caller_order_then_missing_inputs_in_contract_order(
        self, destination: OperationMeta
    ) -> None:
        target = make.SECONDARY_OPERATION_ID
        inputs = {VariableName("report"): "ignored", VariableName("copy"): "1"}
        workflow_vars = {VariableName("pending"): VariableConfig(), VariableName("report"): VariableConfig()}

        errors = _parse_operation_inputs(
            section_parts("next"), destination, inputs, workflow_vars=workflow_vars, assigned_workflow_vars=set()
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
            section_parts("next"), destination, {}, workflow_vars={}, assigned_workflow_vars=set()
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
            section_parts("next"), destination, inputs, workflow_vars=workflow_vars, assigned_workflow_vars=set()
        )

        [error] = result.unwrap_err()
        assert isinstance(error, InvalidOperationInputValue)
        assert error.operation_id == make.SECONDARY_OPERATION_ID
        assert error.variable_name == pending
        assert error.variable_type == IntegerType.name


class TestPrepareTransition:
    def test_workflow_entry_uses_current_task_values_and_initializes_locals(self) -> None:
        artifact = transition_artifact("message", "attempt")
        task = make.task().replace(variables=make.variables(report="current"))
        route = AutomaticTransition.model_validate({"id": "next", "inputs_from": {"message": "report"}})

        changes = prepare_transition(
            artifact,
            task,
            make.work_unit().visit,
            Transition.automatic("start_operation_id", route),
            extra_sources={},
            workflow_updates={},
        ).unwrap()

        state = make.mutable_state(tasks=[task])
        state.apply_changes(changes)
        assert state.tasks[0].variables == make.variables(report="current")
        assert state.work_units[0].visit.variables == make.variables(message="current", attempt=0)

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
        artifact = transition_artifact("report", "message", "attempt")
        task = make.task().replace(variables=make.variables(report="existing"))
        unit = make.work_unit(
            operation_id=artifact_section_id(artifact.id, "start"), variables=make.variables(incoming="private")
        )
        route = AutomaticTransition.model_validate({"id": "next", "inputs_from": {"message": "label"}})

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
        artifact = transition_artifact(name)
        task = make.task()
        unit = make.work_unit(operation_id=artifact_section_id(artifact.id, "start"))
        route = AutomaticTransition.model_validate({"id": "next", "inputs_from": bindings})

        [error] = prepare_transition(
            artifact, task, unit.visit, Transition.automatic("goto", route), extra_sources={}, workflow_updates={}
        ).unwrap_err()

        assert isinstance(error, UnassignedTransitionSource)
        assert error.variable_name == VariableName("report")
        assert error.input_name == VariableName(name)
        assert task.variables == {}

    @pytest.mark.parametrize(("name", "bindings"), [("message", {"message": "pending"}), ("pending", {})])
    def test_reports_unassigned_explicit_and_implicit_sources(self, name: str, bindings: dict[str, str]) -> None:
        artifact = transition_artifact(name)
        task = make.task().replace(variables=make.variables(report="old"))
        unit = make.work_unit(
            operation_id=artifact_section_id(artifact.id, "start"), variables=make.variables(incoming="text")
        )
        route = AutomaticTransition.model_validate({"id": "next", "inputs_from": bindings})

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
        assert native_values(task.variables) == {"report": "old"}

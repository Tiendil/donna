from collections import deque

import pytest
from llm_tool_cli.core.errors import EnvironmentError
from pydantic import ValidationError

from donna.domain.artifact_ids import ArtifactId, ArtifactSectionParts, artifact_section_id
from donna.domain.ids import SectionId, VariableName
from donna.domain.variable_types import IntegerType, StringType
from donna.machine.artifacts import Artifact, ArtifactSection, VariableConfig
from donna.machine.calls import ChildOutput, OperationCall, SourceTypes
from donna.machine.errors import (
    ArtifactSectionNotFound,
    InvalidOperationTransition,
    InvalidTransitionBinding,
    InvalidTransitionDestination,
    LocalVariableShadowsWorkflowVariable,
    MissingWorkflowOutput,
    NoActionDestinations,
    RunWorkflowInvalidInput,
    RunWorkflowInvalidOutput,
    RunWorkflowMissingInput,
    UnassignedTaskVariable,
    UndeclaredOperationInput,
    UndeclaredTaskVariable,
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
    _binding_problem,
    _queue_workflow_calls,
    _resolve_action_destination,
    _transition_destination,
    _workflow_input_errors,
    _workflow_input_problem,
    _workflow_output_errors,
    get_workflow_meta,
    resolve_action_destinations,
    validate_artifacts,
    validate_operation_transitions,
    validate_transition,
    validate_workflow_call,
    variable_defaults,
)
from donna.machine.primitives import Primitive
from donna.machine.tests import make
from donna.machine.tests.helpers import MachineServices, services_scope
from donna.presentation import OperationDiagramConfig, Shape


class TestTransition:
    def test_automatic__keeps_the_field_destination_and_bindings(self) -> None:
        bindings = {VariableName("message"): VariableName("report")}
        route = OperationCall(id=make.SECONDARY_SECTION_ID, inputs_from=bindings)

        assert Transition.automatic("next", route) == Transition(
            destination_id=make.SECONDARY_SECTION_ID, field="next", inputs_from=bindings
        )

    def test_model_validate__requires_explicit_input_mode(self) -> None:
        with pytest.raises(ValidationError) as caught:
            Transition.model_validate({"destination_id": "next", "field": "goto"})

        [error] = caught.value.errors()
        assert error["loc"] == ("inputs_from",)


class TestVariableScopeMeta:
    def test_source_types__includes_workflow_variables_initialized_locals_and_extra_sources(self) -> None:
        pending, count, label, missing = map(VariableName, ("pending", "count", "label", "missing"))
        scope = make.SourceMeta(
            vars={
                count: VariableConfig.model_validate({"type": "integer"}),
                label: make.string_config(default=""),
                missing: make.string_config(),
            },
            inputs=[count],
            allowed_transitions=[],
        )

        assert scope.source_types({pending: make.string_config()}) == {
            pending: StringType.name,
            count: IntegerType.name,
            label: StringType.name,
            VariableName("generated"): StringType.name,
        }

    def test_source_values__reads_captures_and_typed_outputs_without_changing_caller_values(self) -> None:
        report, label = VariableName("report"), VariableName("label")
        scope = OperationMeta(vars={label: make.string_config(default="default")}, allowed_transitions=[])
        workflow = make.variables(report="previous")
        visit = make.variables(label="")
        output = ChildOutput(name=report)

        sources = scope.source_values(workflow, visit, {output: make.variable(42)}, make.variables(report="new"))

        assert sources == {report: make.variable("new"), label: make.variable(""), output: make.variable(42)}
        assert workflow == make.variables(report="previous")
        assert visit == make.variables(label="")

    def test_provides_value__requires_a_default_or_input(self) -> None:
        supplied, defaulted, absent = map(VariableName, ("supplied", "defaulted", "absent"))
        scope = VariableScopeMeta(
            vars={
                supplied: make.string_config(),
                defaulted: make.string_config(default=""),
                absent: make.string_config(),
            },
            inputs=[supplied],
        )

        assert scope.provides_value(supplied)
        assert scope.provides_value(defaulted)
        assert not scope.provides_value(absent)

    def test_bindings_to_check__only_includes_explicit_bindings(self) -> None:
        report, message = VariableName("report"), VariableName("message")
        scope = VariableScopeMeta(vars={report: make.string_config()})
        bindings = {message: report}

        assert scope.bindings_to_check([report, message], bindings) == {message: report}

    def test_local_values__ignores_declarations_and_visit_values(self) -> None:
        scope = VariableScopeMeta(vars={VariableName("label"): make.string_config(default="default")})

        assert scope.local_values(make.variables(label="current")) == {}


class TestWorkflowMeta:
    def test_required_inputs__skips_defaults_and_private_variables_in_contract_order(self) -> None:
        x, y, z, private = map(VariableName, ("x", "y", "z", "private"))
        count = VariableConfig.model_validate({"type": "integer"})
        text = make.string_config()
        meta = WorkflowMeta(
            vars={x: text, y: make.string_config(default=""), z: count, private: make.string_config()},
            inputs=[z, y, x],
        )

        assert list(meta.required_inputs()) == [(z, count), (x, text)]

    def test_bindings_to_check__adds_implicit_workflow_reads_without_changing_explicit_bindings(self) -> None:
        report, summary = VariableName("report"), VariableName("summary")
        workflow = WorkflowMeta(vars={report: make.string_config(), summary: make.string_config()})
        explicit = {summary: report}

        bindings = workflow.bindings_to_check([report, summary, VariableName("local")], explicit)

        assert bindings == {report: report, summary: report}
        assert explicit == {summary: report}

    def test_output_declarations__yields_only_outputs_in_contract_order(self) -> None:
        x, y, z = map(VariableName, "xyz")
        label = VariableConfig.model_validate({"type": "string", "description": "Label"})
        count = VariableConfig.model_validate({"type": "integer"})
        workflow = WorkflowMeta(vars={x: label, y: make.string_config(), z: count}, outputs=[z, x])

        assert list(workflow.output_declarations()) == [(z, count), (x, label)]

    def test_output_declarations__omitted_outputs_yield_nothing(self) -> None:
        workflow = WorkflowMeta(vars={VariableName("x"): make.string_config()})

        assert list(workflow.output_declarations()) == []

    def test_collect_outputs__no_outputs_returns_an_empty_mapping(self) -> None:
        assert WorkflowMeta().collect_outputs(make.PRIMARY_OPERATION_ID, {}).unwrap() == {}

    def test_collect_outputs__selects_current_values_in_contract_order(self) -> None:
        x, y, z = map(VariableName, "xyz")
        workflow = WorkflowMeta(
            vars={x: make.string_config(default="original"), y: make.string_config(), z: make.string_config()},
            outputs=[z, x],
        )
        values = make.variables(x="", y="private", z="current")

        outputs = workflow.collect_outputs(make.PRIMARY_OPERATION_ID, values).unwrap()

        assert list(outputs.items()) == [(z, make.variable("current")), (x, make.variable(""))]

    def test_collect_outputs__reports_all_invalid_outputs_in_contract_order(self) -> None:
        x, y, z = map(VariableName, "xyz")
        workflow_id = make.PRIMARY_OPERATION_ID
        workflow = WorkflowMeta(vars={name: make.string_config() for name in (x, y, z)}, outputs=[z, x, y])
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
        operation = OperationMeta(allowed_transitions=[], vars={x: make.string_config()}, inputs=[x, y])

        assert operation.validate_variables(
            make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, {y: make.string_config()}
        ).is_ok()

    def test_validate_variables__reports_shadowing_before_undeclared_inputs(self) -> None:
        x, y = VariableName("x"), VariableName("y")
        operation = OperationMeta(allowed_transitions=[], vars={x: make.string_config()}, inputs=[y])

        result = operation.validate_variables(make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, {x: make.string_config()})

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
        operation = OperationMeta(allowed_transitions=[], vars={x: make.string_config()}, inputs=[VariableName("z")])
        workflow_vars = {y: make.string_config()}

        result = operation._validate_no_variable_shadowing(make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, workflow_vars)

        assert result.is_ok()

    def test_validate_no_variable_shadowing__rejects_shadowing_even_for_private_locals(self) -> None:
        x = VariableName("x")
        operation = OperationMeta(allowed_transitions=[], vars={x: make.string_config()})
        workflow_vars = {x: make.string_config()}

        result = operation._validate_no_variable_shadowing(make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, workflow_vars)

        assert result.unwrap_err() == [
            LocalVariableShadowsWorkflowVariable(
                artifact_id=make.ARTIFACT_ID, section_id=make.SECONDARY_SECTION_ID, variable_name=x
            )
        ]

    def test_validate_input_declarations__accepts_inputs_from_both_scopes(self) -> None:
        x, y = VariableName("x"), VariableName("y")
        operation = OperationMeta(allowed_transitions=[], vars={x: make.string_config()}, inputs=[x, y])
        workflow_vars = {y: make.string_config()}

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
        operation = OperationMeta(allowed_transitions=[], vars={x: make.string_config()}, referenced_variables=[x, y])
        workflow_vars = {y: make.string_config()}

        result = operation.validate_body_references(make.ARTIFACT_ID, make.SECONDARY_SECTION_ID, workflow_vars)

        assert result.is_ok()

    def test_validate_body_references__reports_the_first_undeclared_name_case_sensitively(self) -> None:
        x, other = VariableName("x"), VariableName("X")
        operation = OperationMeta(
            allowed_transitions=[], vars={x: make.string_config()}, referenced_variables=[x, other, VariableName("y")]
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
            allowed_transitions=[],
            vars={x: make.string_config(), z: make.string_config()},
            referenced_variables=[x, y],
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
                VariableName("label"): make.string_config(default="default"),
                VariableName("suffix"): make.string_config(default="!"),
            },
        )
        visit = make.variables(label="")

        assert operation.local_values(visit) == make.variables(label="", suffix="!")
        assert visit == make.variables(label="")

    def test_requires_assignment__uses_only_local_defaults_and_assigned_workflow_values(self) -> None:
        artifact = make.transition_artifact("message", "attempt", "pending", "requested")
        destination = artifact.get_section(make.SECONDARY_SECTION_ID).unwrap().meta
        assert isinstance(destination, OperationMeta)
        assigned = {VariableName("requested")}

        assert destination.requires_assignment(VariableName("message"), assigned)
        assert not destination.requires_assignment(VariableName("attempt"), assigned)
        assert destination.requires_assignment(VariableName("pending"), assigned)
        assert not destination.requires_assignment(VariableName("requested"), assigned)


class TestOperationConfig:
    @pytest.mark.parametrize(
        ("mode", "expected"),
        [(FsmMode.normal, Shape.rectangle), (FsmMode.start, Shape.rectangle), (FsmMode.final, Shape.stadium)],
    )
    def test_resolve_diagram__only_final_mode_defaults_to_stadium(self, mode: FsmMode, expected: Shape) -> None:
        config = OperationConfig(
            id=make.SECONDARY_SECTION_ID,
            kind=make.PRIMITIVE_PATH,
            fsm_mode=mode,
            diagram=OperationDiagramConfig(label="Review"),
        )

        assert config.resolve_diagram("Original heading").shape == expected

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
                VariableName("label"): make.string_config(default=""),
                VariableName("attempt"): VariableConfig.model_validate({"type": "integer", "default": 0}),
                VariableName("missing"): make.string_config(),
            }
        )

        assert defaults == make.variables(label="", attempt=0)


class TestGetWorkflowMeta:
    def test_returns_the_primary_workflow_metadata(self) -> None:
        meta = WorkflowMeta(vars={VariableName("x"): make.string_config(default="value")})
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


def _child(meta: WorkflowMeta | None, *operations: ArtifactSection) -> Artifact:
    primary = make.artifact_section(artifact_id=make.CHILD_ID, primary=True, meta=meta)
    return Artifact(id=make.CHILD_ID, sections=[primary, *operations])


def _next_section(owner: ArtifactId = make.ARTIFACT_ID) -> ArtifactSection:
    message = VariableName("message")
    meta = OperationMeta(allowed_transitions=[], vars={message: make.string_config(default="")}, inputs=[message])
    return make.artifact_section(id=make.SECONDARY_SECTION_ID, artifact_id=owner, meta=meta)


def _caller(*calls: ArtifactSection, workflow: WorkflowMeta | None = None) -> Artifact:
    primary = make.artifact_section(primary=True, meta=workflow or WorkflowMeta())
    return make.artifact([primary, *calls, _next_section()])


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
            WorkflowCallMeta(workflow_id=make.CHILD_ID, inputs_from={}, outputs_from={}, allowed_transitions=routes)

        [error] = caught.value.errors()
        assert error["loc"] == ("allowed_transitions",)

    def test_child_input_types__accepts_workflow_values_and_initialized_locals_only(self) -> None:
        local, pending, label = map(VariableName, ("local", "pending", "label"))
        call = make.workflow_call("call", outputs_from={"local": "result"}).meta
        assert isinstance(call, WorkflowCallMeta)
        variables = {pending: VariableConfig.model_validate({"type": "integer"})}

        assert call.child_input_types(variables) == {pending: IntegerType.name, label: StringType.name}
        assert call.replace(inputs=[local]).child_input_types(variables)[local] == StringType.name

    def test_source_types__includes_mapped_locals_without_inputs_or_defaults(self) -> None:
        local = VariableName("local")
        mapped = make.workflow_call("call", outputs_from={"local": "result"}).meta
        ignored = make.workflow_call("call", outputs_from={}).meta
        assert isinstance(mapped, WorkflowCallMeta)
        assert isinstance(ignored, WorkflowCallMeta)

        assert mapped.source_types({}) == {local: StringType.name, VariableName("label"): StringType.name}
        assert local not in ignored.source_types({})

    def test_output_sources__uses_the_same_qualified_keys_for_types_and_values(self) -> None:
        count = VariableName("count")
        output = ChildOutput(name=count)

        assert WorkflowCallMeta.output_sources({count: IntegerType.name}) == {output: IntegerType.name}
        assert WorkflowCallMeta.output_sources(make.variables(count=0)) == {output: make.variable(0)}


class TestWorkflowOutputErrors:
    @pytest.mark.parametrize(("output", "target"), [("missing", "result"), ("x", "unknown"), ("x", "count")])
    def test_identifies_invalid_output_and_target(self, output: str, target: str) -> None:
        call = make.workflow_call("call", outputs_from={target: output})
        output_types = {VariableName("x"): StringType.name}
        variables = {
            VariableName("result"): make.string_config(),
            VariableName("count"): VariableConfig.model_validate({"type": "integer"}),
        }

        caller = _caller(call, workflow=WorkflowMeta(vars=variables))
        [error] = _workflow_output_errors(caller, call, variables, output_types)

        assert isinstance(error, RunWorkflowInvalidOutput)
        assert error.artifact_id == make.ARTIFACT_ID
        assert error.section_id == call.id
        assert error.workflow_id == make.CHILD_ID
        assert error.output_name == output
        assert error.variable_name == target
        assert error.reason


class TestWorkflowInputProblem:
    def test_distinguishes_a_child_output_from_a_caller_variable_with_the_same_name(self) -> None:
        text, report = VariableName("text"), VariableName("report")
        sources: SourceTypes = {report: StringType.name}
        declarations = {text: make.string_config(), report: make.string_config()}
        child = WorkflowMeta(vars=declarations, inputs=[text], outputs=[report])

        problem = _workflow_input_problem(sources, child, text, ChildOutput(name=report))

        assert problem is not None
        assert "child:report" in problem
        assert _workflow_input_problem(sources, child, text, report) is None


class TestWorkflowInputErrors:
    def test_accepts_a_local_default_and_an_unassigned_workflow_variable(self) -> None:
        x, y = VariableName("x"), VariableName("y")
        call = make.workflow_call("call", inputs_from={"x": "label", "y": "pending"}, outputs_from={})
        child = WorkflowMeta(vars={x: make.string_config(), y: make.string_config()}, inputs=[x, y])

        assert list(_workflow_input_errors(call, {VariableName("pending"): make.string_config()}, child)) == []

    @pytest.mark.parametrize(
        ("name", "source"),
        [("private", "label"), ("unknown", "label"), ("x", "missing"), ("x", "count"), ("x", "local")],
    )
    def test_rejects_invalid_input_bindings_even_with_a_future_child_result(self, name: str, source: str) -> None:
        x = VariableName("x")
        call = make.workflow_call("call", inputs_from={name: source}, outputs_from={"local": "x"})
        variables = {VariableName("count"): VariableConfig.model_validate({"type": "integer"})}
        declarations = {x: make.string_config(default=""), VariableName("private"): make.string_config()}
        child = WorkflowMeta(vars=declarations, inputs=[x], outputs=[x])

        [error] = _workflow_input_errors(call, variables, child)

        assert isinstance(error, RunWorkflowInvalidInput)
        assert error.artifact_id == make.ARTIFACT_ID
        assert error.section_id == call.id
        assert error.workflow_id == make.CHILD_ID
        assert error.input_name == name
        assert error.variable_name == source
        assert error.reason


class TestValidateWorkflowCall:
    def test_accepts_a_direct_child_output_without_a_capture(self) -> None:
        label = VariableName("label")
        call = make.workflow_call("call", outputs_from={}, next_inputs_from={"message": ChildOutput(name=label)})
        child = _child(WorkflowMeta(vars={label: make.string_config()}, outputs=[label]))

        assert validate_workflow_call(_caller(call), call, child).is_ok()

    @pytest.mark.parametrize("exported", [False, True], ids=["private", "wrong-type"])
    def test_rejects_an_unavailable_child_output_even_with_a_matching_local(self, exported: bool) -> None:
        label = VariableName("label")
        call = make.workflow_call("call", outputs_from={}, next_inputs_from={"message": ChildOutput(name=label)})
        declaration = VariableConfig.model_validate({"type": "integer"}) if exported else make.string_config()
        child = _child(WorkflowMeta(vars={label: declaration}, outputs=[label] if exported else []))

        [error] = validate_workflow_call(_caller(call), call, child).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.section_id == call.id
        assert error.field == "next"
        assert error.destination_id == make.SECONDARY_SECTION_ID
        assert error.input_name == VariableName("message")
        assert "child:label" in error.reason
        if exported:
            assert "integer" in error.reason
            assert "string" in error.reason

    def test_accepts_repeated_sources_for_required_child_inputs(self) -> None:
        x, y = VariableName("x"), VariableName("y")
        call = make.workflow_call("call", inputs_from={"x": "label", "y": "label"}, outputs_from={})
        caller = _caller(call)
        child = _child(WorkflowMeta(vars={x: make.string_config(), y: make.string_config()}, inputs=[x, y]))

        assert validate_workflow_call(caller, call, child).is_ok()

    def test_reports_only_unbound_required_inputs(self) -> None:
        x, y, z = map(VariableName, "xyz")
        call = make.workflow_call("call", inputs_from={"x": "label"}, outputs_from={})
        caller = _caller(call)
        variables = {x: make.string_config(), y: make.string_config(), z: make.string_config(default="")}
        child = _child(WorkflowMeta(vars=variables, inputs=[x, y, z]))

        [error] = validate_workflow_call(caller, call, child).unwrap_err()

        assert isinstance(error, RunWorkflowMissingInput)
        assert error.variable_name == y

    @pytest.mark.parametrize("output", ["x", "y"])
    def test_accepts_selected_outputs_into_both_scopes_with_only_defaulted_child_inputs(self, output: str) -> None:
        x, y, z = map(VariableName, "xyz")
        call = make.workflow_call("call", outputs_from={"local": "x", "result": output})
        parent = WorkflowMeta(vars={VariableName("result"): make.string_config()})
        caller = _caller(call, workflow=parent)
        child = _child(
            WorkflowMeta(
                vars={key: make.string_config(default="") for key in (x, y, z)}, inputs=[x], outputs=[x, y, z]
            )
        )

        assert validate_workflow_call(caller, call, child).is_ok()

    def test_rejects_a_declared_variable_outside_the_child_output_list(self) -> None:
        call = make.workflow_call("call", outputs_from={"local": "private"})
        caller = _caller(call)
        child = _child(WorkflowMeta(vars={VariableName("private"): make.string_config(default="private")}))

        [error] = validate_workflow_call(caller, call, child).unwrap_err()

        assert isinstance(error, RunWorkflowInvalidOutput)
        assert error.output_name == "private"
        assert error.variable_name == "local"

    def test_rejects_non_workflow_primary_section(self) -> None:
        child = _child(None)
        call = make.workflow_call("call", outputs_from={})
        caller = _caller(call)

        assert validate_workflow_call(caller, call, child).unwrap_err() == [
            WorkflowSectionNotWorkflow(artifact_id=child.id, section_id=make.PRIMARY_SECTION_ID)
        ]


class TestQueueWorkflowCalls:
    def test_propagates_child_lookup_failure_without_queueing_an_artifact(self) -> None:
        failure = EnvironmentError(code="unavailable", message="Cannot load workflow")
        pending: deque[Artifact] = deque()

        with services_scope(MachineServices(artifact_error=[failure])):
            result = _queue_workflow_calls(make.artifact([make.workflow_call("call", outputs_from={})]), pending)

        assert result.unwrap_err() == [failure]
        assert not pending


class TestValidateArtifacts:
    def test_checks_every_call_and_visits_a_shared_recursive_child_once_even_after_input_errors(self) -> None:
        x = VariableName("x")
        required = WorkflowMeta(vars={x: make.string_config()}, inputs=[x])
        first = make.workflow_call("first", outputs_from={})
        second = make.workflow_call("second", outputs_from={})
        recursive = make.workflow_call("again", make.CHILD_ID, outputs_from={})
        caller = _caller(first, second)
        child = _child(required, recursive, _next_section(make.CHILD_ID))

        with services_scope(MachineServices(artifact=child, primitive=Primitive())):
            result = validate_artifacts([caller])

        assert result.unwrap_err() == [
            RunWorkflowMissingInput(
                artifact_id=section.artifact_id,
                section_id=section.id,
                workflow_id=make.CHILD_ID,
                variable_name=x,
                variable_type=StringType.name,
            )
            for section in (first, second, recursive)
        ]


class TestBindingProblem:
    def test_checks_the_type_of_the_selected_source_when_names_match(self) -> None:
        report, message = VariableName("report"), VariableName("message")
        output = ChildOutput(name=report)
        sources: SourceTypes = {report: StringType.name, output: IntegerType.name}
        destination = OperationMeta(inputs=[message], vars={message: make.string_config()}, allowed_transitions=[])

        problem = _binding_problem(destination, {}, sources, message, output)

        assert problem is not None
        assert "child:report" in problem
        assert _binding_problem(destination, {}, sources, message, report) is None


class TestValidateTransition:
    def test_rejects_a_child_output_on_an_operation_that_does_not_call_a_workflow(self) -> None:
        artifact = make.transition_artifact("message")
        source = artifact.get_section(SectionId("start")).unwrap()
        route = Transition(
            destination_id=make.SECONDARY_SECTION_ID,
            field="next",
            inputs_from={VariableName("message"): ChildOutput(name=VariableName("label"))},
        )

        [error] = validate_transition(artifact, source, route).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.input_name == VariableName("message")
        assert error.field == "next"

    @pytest.mark.parametrize("scope", ["operation", "workflow"])
    def test_rejects_an_extra_source_that_shares_a_variable_name(self, scope: str) -> None:
        name = VariableName("generated")
        declarations = {name: make.string_config(default="ready")}
        route = Transition(
            destination_id=make.SECONDARY_SECTION_ID, field="then", inputs_from={VariableName("message"): name}
        )
        workflow = make.artifact_section(
            primary=True, meta=WorkflowMeta(vars=declarations if scope == "workflow" else {})
        )
        source = make.artifact_section(
            id=SectionId("start"),
            meta=make.SourceMeta(allowed_transitions=[route], vars=declarations if scope == "operation" else {}),
        )
        destination = make.transition_artifact("message").get_section(route.destination_id).unwrap()
        artifact = make.artifact([workflow, source, destination])

        [error] = validate_transition(artifact, source, route).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.section_id == source.id
        assert error.field == route.field
        assert error.destination_id == destination.id
        assert error.input_name == VariableName("message")

    def test_workflow_entry_accepts_inputs_and_defaults_before_values_are_known(self) -> None:
        artifact = make.transition_artifact("message", "pending", "requested", "report")
        route = OperationCall.model_validate(
            {"id": "next", "inputs_from": {"message": "requested", "pending": "report"}}
        )

        result = validate_transition(
            artifact, artifact.primary_section().unwrap(), Transition.automatic("start", route)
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
        artifact = make.transition_artifact(name)
        route = OperationCall.model_validate({"id": "next", "inputs_from": bindings})

        [error] = validate_transition(
            artifact, artifact.primary_section().unwrap(), Transition.automatic("start", route)
        ).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.section_id == make.PRIMARY_SECTION_ID
        assert error.field == "start"
        assert error.destination_id == make.SECONDARY_SECTION_ID
        assert error.input_name == VariableName(name)

    @pytest.mark.parametrize("destination", ["missing", "workflow"])
    def test_requires_an_operation_in_the_artifact(self, destination: str) -> None:
        artifact = make.transition_artifact()
        source = artifact.get_section(SectionId("start")).unwrap()
        transition = Transition(destination_id=SectionId(destination), field="on_exit.124", inputs_from={})

        [error] = validate_transition(artifact, source, transition).unwrap_err()

        assert isinstance(error, InvalidTransitionDestination)
        assert error.artifact_id == artifact.id
        assert error.section_id == source.id
        assert error.destination_id == SectionId(destination)
        assert error.field == "on_exit.124"

    @pytest.mark.parametrize("name", ["incoming", "label", "pending", "generated"])
    def test_accepts_visible_sources_of_the_input_type(self, name: str) -> None:
        artifact = make.transition_artifact("message", "attempt")
        source = artifact.get_section(SectionId("start")).unwrap()
        route = OperationCall.model_validate({"id": "next", "inputs_from": {"message": name, "attempt": "count"}})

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
        artifact = make.transition_artifact(input_name)
        source = artifact.get_section(SectionId("start")).unwrap()
        route = OperationCall.model_validate({"id": "next", "inputs_from": bindings})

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
        primary, source, destination = make.transition_artifact("message").sections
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
        artifact = make.transition_artifact("message")
        target = make.section_parts("next")

        result = _resolve_action_destination(artifact, make.section_parts("start"), target)

        assert result.unwrap() == artifact.get_section(target.section_id).unwrap().meta

    @pytest.mark.parametrize(
        ("source", "target"),
        [
            (make.section_parts("start"), make.section_parts("next", ArtifactId("@/workflows/other.donna.md"))),
            (make.section_parts("workflow"), make.section_parts("next")),
            (make.section_parts("start"), make.section_parts("start")),
        ],
        ids=["other-artifact", "non-operation-source", "disallowed-target"],
    )
    def test_rejects_an_invalid_transition(self, source: ArtifactSectionParts, target: ArtifactSectionParts) -> None:
        result = _resolve_action_destination(make.transition_artifact(), source, target)

        assert result.unwrap_err() == [
            InvalidOperationTransition(operation_id=source.full_id, next_operation_id=target.full_id)
        ]

    def test_propagates_missing_source_section(self) -> None:
        primary, _, target = make.transition_artifact().sections
        artifact = make.artifact([primary, target])

        result = _resolve_action_destination(artifact, make.section_parts("start"), make.section_parts("next"))

        assert result.unwrap_err() == [ArtifactSectionNotFound(artifact_id=artifact.id, section_id=SectionId("start"))]

    def test_reports_the_field_of_a_missing_external_destination(self) -> None:
        primary, source, target = make.transition_artifact().sections
        route = Transition(destination_id=target.id, field="choose", inputs_from=None)
        source = source.replace(meta=OperationMeta(allowed_transitions=[route]))
        artifact = make.artifact([primary, source])

        result = _resolve_action_destination(artifact, make.section_parts("start"), make.section_parts("next"))

        assert result.unwrap_err() == [
            InvalidTransitionDestination(
                artifact_id=artifact.id, section_id=source.id, field="choose", destination_id=target.id
            )
        ]


class TestTransitionDestination:
    def test_returns_the_destinations_contract(self) -> None:
        artifact = make.transition_artifact("message")
        destination = make.SECONDARY_SECTION_ID

        route = Transition(destination_id=destination, field="goto", inputs_from=None)
        result = _transition_destination(artifact, SectionId("start"), route)

        assert result.unwrap() == artifact.get_section(destination).unwrap().meta

    @pytest.mark.parametrize("target", ["missing", "workflow"])
    def test_identifies_the_source_of_an_invalid_destination(self, target: str) -> None:
        artifact = make.transition_artifact()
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
        artifact = make.transition_artifact("report", "attempt")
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
            declarations, destinations = resolve_action_destinations(make.section_parts("start").full_id).unwrap()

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
        artifact = make.transition_artifact()

        with services_scope(MachineServices(artifact=artifact)):
            result = resolve_action_destinations(artifact_section_id(artifact.id, name))

        assert result.unwrap_err() == [NoActionDestinations(artifact_id=artifact.id, section_id=SectionId(name))]

    def test_rejects_source_with_only_automatic_destinations(self) -> None:
        primary, source, target = make.transition_artifact().sections
        route = Transition(destination_id=target.id, field="next", inputs_from={})
        artifact = make.artifact([primary, source.replace(meta=OperationMeta(allowed_transitions=[route])), target])

        with services_scope(MachineServices(artifact=artifact)):
            result = resolve_action_destinations(make.section_parts("start").full_id)

        assert result.unwrap_err() == [NoActionDestinations(artifact_id=artifact.id, section_id=source.id)]

    def test_propagates_missing_source(self) -> None:
        primary, _, target = make.transition_artifact().sections
        artifact = make.artifact([primary, target])

        with services_scope(MachineServices(artifact=artifact)):
            result = resolve_action_destinations(make.section_parts("start").full_id)

        assert result.unwrap_err() == [ArtifactSectionNotFound(artifact_id=artifact.id, section_id=SectionId("start"))]

    def test_reports_missing_destination_with_the_external_field(self) -> None:
        primary, source, target = make.transition_artifact().sections
        route = Transition(destination_id=target.id, field="choose", inputs_from=None)
        source = source.replace(meta=OperationMeta(allowed_transitions=[route]))
        artifact = make.artifact([primary, source])

        with services_scope(MachineServices(artifact=artifact)):
            result = resolve_action_destinations(make.section_parts("start").full_id)

        assert result.unwrap_err() == [
            InvalidTransitionDestination(
                artifact_id=artifact.id, section_id=source.id, field="choose", destination_id=target.id
            )
        ]

    def test_validates_inputs_against_the_workflow_and_destination_declarations(self) -> None:
        artifact = make.transition_artifact("report", "incoming")

        with services_scope(MachineServices(artifact=artifact)):
            result = resolve_action_destinations(make.section_parts("start").full_id)

        assert result.unwrap_err() == [
            UndeclaredOperationInput(
                artifact_id=artifact.id, section_id=make.SECONDARY_SECTION_ID, variable_name=VariableName("incoming")
            )
        ]

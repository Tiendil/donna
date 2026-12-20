from collections.abc import Iterator

import pytest
from pydantic import ValidationError

from donna.domain.artifact_ids import artifact_section_id
from donna.domain.entities import VariableValue
from donna.domain.ids import SectionId, VariableName
from donna.domain.variable_types import IntegerType, StringType
from donna.machine.artifacts import Artifact, ArtifactSection, VariableConfig
from donna.machine.errors import (
    InvalidTransitionBinding,
    InvalidTransitionDestination,
    InvalidWorkflowInputValue,
    MissingWorkflowInput,
    PrimitiveNotAvailable,
    UnassignedTransitionSource,
    UnexpectedWorkflowInput,
    WorkflowInputTypeMismatch,
    WorkflowSectionNotWorkflow,
)
from donna.machine.operations import (
    AutomaticTransition,
    FsmMode,
    OperationConfig,
    OperationMeta,
    VariableScopeMeta,
    WorkflowMeta,
    get_workflow_meta,
    prepare_transition,
    prepare_workflow_start,
    validate_transition,
    variable_defaults,
)
from donna.machine.primitives import Primitive
from donna.machine.state import MutableState
from donna.machine.tests import make
from donna.machine.tests.helpers import MachineServices, native_values, services_scope


def workflow_artifact(meta: WorkflowMeta) -> Artifact:
    return make.artifact([make.artifact_section(primary=True, meta=meta)])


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


class TestVariableScopeMeta:
    def test_bindings_to_check__only_includes_explicit_bindings(self) -> None:
        report, message = VariableName("report"), VariableName("message")
        scope = VariableScopeMeta(vars={report: VariableConfig()})
        route = AutomaticTransition(id=make.SECONDARY_SECTION_ID, inputs_from={message: report})

        assert scope.bindings_to_check([report, message], route) == {message: report}

    def test_local_values__ignores_declarations_and_visit_values(self) -> None:
        scope = VariableScopeMeta(vars={VariableName("label"): VariableConfig(default="default")})

        assert scope.local_values(make.variables(label="current")) == {}


class TestWorkflowMeta:
    def test_bindings_to_check__adds_only_implicit_workflow_reads_without_changing_the_route(self) -> None:
        report, summary = VariableName("report"), VariableName("summary")
        workflow = WorkflowMeta(vars={report: VariableConfig(), summary: VariableConfig()})
        route = AutomaticTransition(id=make.SECONDARY_SECTION_ID, inputs_from={summary: report})

        bindings = workflow.bindings_to_check([report, summary, VariableName("local")], route)

        assert bindings == {report: report, summary: report}
        assert route.inputs_from == {summary: report}


class TestOperationMeta:
    def test_local_values__visit_overrides_defaults_without_changing_the_visit(self) -> None:
        operation = OperationMeta(
            allowed_transitions=set(),
            vars={
                VariableName("label"): VariableConfig(default="default"),
                VariableName("suffix"): VariableConfig(default="!"),
            },
        )
        visit = make.variables(label="")

        assert operation.local_values(visit) == make.variables(label="", suffix="!")
        assert visit == make.variables(label="")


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
        state = machine_context.caches.state.load().unwrap().mutator()
        assert state == MutableState.build()
        assert machine_context.output.journal_records == []

        machine_context.artifacts.artifact = make.artifact([primary])
        change.apply_to(state)

        [task] = state.tasks
        assert task.variables == make.variables(x="", y=0)
        [record] = machine_context.output.journal_records
        assert record.message == "Start workflow `Cached workflow`"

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
    def test_workflow_entry_accepts_inputs_and_defaults_before_values_are_known(self) -> None:
        artifact = transition_artifact("message", "pending", "requested", "report")
        route = AutomaticTransition.model_validate(
            {"id": "next", "inputs_from": {"message": "requested", "pending": "report"}}
        )

        result = validate_transition(
            artifact, artifact.primary_section().unwrap(), ("start_operation_id", route), extra_sources={}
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
            artifact, artifact.primary_section().unwrap(), ("start_operation_id", route), extra_sources={}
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
    def test_workflow_entry_uses_current_task_values_and_initializes_locals(self) -> None:
        artifact = transition_artifact("message", "attempt")
        task = make.task().replace(variables=make.variables(report="current"))
        route = AutomaticTransition.model_validate({"id": "next", "inputs_from": {"message": "report"}})

        changes = prepare_transition(
            artifact, task, make.work_unit(), ("start_operation_id", route), extra_sources={}, workflow_updates={}
        ).unwrap()

        state = make.mutable_state(tasks=[task])
        state.apply_changes(changes)
        assert state.tasks[0].variables == make.variables(report="current")
        assert state.work_units[0].variables == make.variables(message="current", attempt=0)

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

    def test_keeps_workflow_values_and_applies_defaults_to_a_fresh_visit(self) -> None:
        artifact = transition_artifact("report", "message", "attempt")
        task = make.task().replace(variables=make.variables(report="existing"))
        unit = make.work_unit(
            operation_id=artifact_section_id(artifact.id, "start"), variables=make.variables(incoming="private")
        )
        route = AutomaticTransition.model_validate({"id": "next", "inputs_from": {"message": "label"}})

        changes = prepare_transition(artifact, task, unit, ("goto", route), extra_sources={}, workflow_updates={})

        state = make.mutable_state(tasks=[task])
        state.apply_changes(changes.unwrap())
        assert native_values(state.tasks[0].variables) == {"report": "existing"}
        assert state.tasks[0].variables[VariableName("report")].type.name == StringType.name
        assert native_values(state.work_units[0].variables) == {"message": "", "attempt": 0}

    @pytest.mark.parametrize(("name", "bindings"), [("report", {}), ("message", {"message": "report"})])
    def test_does_not_restore_missing_workflow_values_from_declaration_defaults(
        self, name: str, bindings: dict[str, str]
    ) -> None:
        artifact = transition_artifact(name)
        task = make.task()
        unit = make.work_unit(operation_id=artifact_section_id(artifact.id, "start"))
        route = AutomaticTransition.model_validate({"id": "next", "inputs_from": bindings})

        [error] = prepare_transition(
            artifact, task, unit, ("goto", route), extra_sources={}, workflow_updates={}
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

import pytest
from llm_tool_cli.output import output
from llm_tool_cli.protocol.logic_cells import ContentCell

from donna.context.tests.helpers import FakeOutputEmitter
from donna.domain.ids import VariableName
from donna.machine.artifacts import Artifact, VariableConfig
from donna.machine.changes import ChangeAddWorkUnit
from donna.machine.errors import InvalidTransitionBinding, UnassignedTransitionSource
from donna.machine.operations import FsmMode, OperationMeta, Transition, WorkflowMeta, validate_operation_transitions
from donna.machine.tests import make as machine_make
from donna.presentation import Shape
from donna.primitives.sections.output import Output, OutputConfig, OutputMissingNextOperation
from donna.primitives.tests import make
from donna.workspaces.tests import make as workspace_make


def output_artifact(inputs: dict[str, str], message: VariableConfig) -> Artifact:
    workflow = machine_make.artifact_section(
        primary=True, meta=WorkflowMeta(vars={VariableName("pending"): machine_make.string_config()})
    )
    source = machine_make.artifact_section(
        id=make.section_id("start"),
        description="Agent message",
        meta=OperationMeta(
            allowed_transitions=[
                Transition(
                    destination_id=machine_make.SECONDARY_SECTION_ID,
                    field="next",
                    inputs_from={VariableName(name): VariableName(source) for name, source in inputs.items()},
                )
            ]
        ),
    )
    destination = machine_make.artifact_section(
        id=machine_make.SECONDARY_SECTION_ID,
        meta=OperationMeta(
            fsm_mode=FsmMode.final,
            allowed_transitions=[],
            vars={VariableName("message"): message},
            inputs=[VariableName("message")],
        ),
    )
    return machine_make.artifact([workflow, source, destination])


class TestOutputConfig:
    def test_resolve_diagram__label_preserves_output_shape(self) -> None:
        config = OutputConfig.model_validate(
            {"id": "show", "kind": "donna.lib.output", "next": "done()", "diagram": {"label": "Report"}}
        )

        diagram = config.resolve_diagram("Show")

        assert diagram.label == "Report"
        assert diagram.shape == Shape.parallelogram


class TestOutput:
    @pytest.mark.parametrize(
        ("invocation", "bindings"),
        [
            ("next()", {}),
            ("next(message=report, copy=report)", {"message": "report", "copy": "report"}),
        ],
    )
    def test_markdown_construct_meta__records_next_operation_transition(
        self, invocation: str, bindings: dict[str, str]
    ) -> None:
        result = Output().markdown_construct_meta(
            artifact_id=machine_make.ARTIFACT_ID,
            source=workspace_make.section_source(),
            section_config=OutputConfig.model_validate(
                {"id": "start", "kind": "donna.lib.output", "fsm_mode": "start", "next": invocation}
            ),
            description="message",
        )

        assert result.is_ok()
        meta = result.unwrap()
        assert isinstance(meta, OperationMeta)
        assert meta.fsm_mode == FsmMode.start
        assert meta.allowed_transitions == [
            Transition(
                destination_id=make.section_id("next"),
                field="next",
                inputs_from={VariableName(name): VariableName(source) for name, source in bindings.items()},
            )
        ]

    def test_markdown_construct_meta__requires_next_operation(self) -> None:
        result = Output().markdown_construct_meta(
            artifact_id=machine_make.ARTIFACT_ID,
            source=workspace_make.section_source(),
            section_config=OutputConfig(
                id=make.section_id("start"),
                kind=make.primitive_kind("donna.primitives.sections.output.Output"),
            ),
            description="message",
        )

        [error] = result.unwrap_err()
        assert isinstance(error, OutputMissingNextOperation)
        assert error.artifact_id == machine_make.ARTIFACT_ID
        assert error.section_id == make.section_id("start")

    @pytest.mark.parametrize("inputs", [{}, {"message": "stdout"}])
    def test_validate_operation_transitions__rejects_missing_binding_or_script_stream(
        self, inputs: dict[str, str]
    ) -> None:
        artifact = output_artifact(inputs, machine_make.string_config())
        section = artifact.get_section(make.section_id("start")).unwrap()

        [error] = validate_operation_transitions(artifact, section).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.section_id == make.section_id("start")
        assert error.destination_id == machine_make.SECONDARY_SECTION_ID
        assert error.field == "next"
        assert error.input_name == VariableName("message")

    def test_execute_section__empty_call_emits_message_and_applies_destination_default(self) -> None:
        emitter = FakeOutputEmitter()
        artifact = output_artifact({}, machine_make.string_config(default="ready"))

        with output.scope(emitter):
            result = Output().execute_section(
                machine_make.task(),
                machine_make.work_unit(operation_id=make.operation_id("start")),
                artifact,
                make.section_id("start"),
            )

        assert result.is_ok()
        [cell] = emitter.cells
        assert isinstance(cell, ContentCell)
        assert cell.kind == "info"
        assert cell.content == "Agent message"
        [change] = result.unwrap()
        assert isinstance(change, ChangeAddWorkUnit)
        assert change.visit.operation_id == machine_make.SECONDARY_OPERATION_ID
        assert change.visit.variables == machine_make.variables(message="ready")

    def test_execute_section__unassigned_source_prevents_emission_even_with_a_destination_default(self) -> None:
        emitter = FakeOutputEmitter()
        artifact = output_artifact({"message": "pending"}, machine_make.string_config(default="ready"))
        unit = machine_make.work_unit(operation_id=make.operation_id("start"))

        with output.scope(emitter):
            result = Output().execute_section(machine_make.task(), unit, artifact, make.section_id("start"))

        [error] = result.unwrap_err()
        assert isinstance(error, UnassignedTransitionSource)
        assert error.field == "next"
        assert error.variable_name == VariableName("pending")
        assert emitter.cells == []

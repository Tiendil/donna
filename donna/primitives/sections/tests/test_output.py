import pytest
from llm_tool_cli.output import output
from llm_tool_cli.protocol.logic_cells import ContentCell

from donna.context.tests.helpers import FakeOutputEmitter
from donna.domain.ids import VariableName
from donna.machine.artifacts import Artifact, AutomaticTransition, VariableConfig
from donna.machine.changes import ChangeAddWorkUnit
from donna.machine.errors import InvalidTransitionBinding, UnassignedTransitionSource
from donna.machine.operations import FsmMode, OperationMeta, WorkflowMeta
from donna.machine.tests import make as machine_make
from donna.primitives.sections.output import Output, OutputConfig, OutputMeta, OutputMissingNextOperation
from donna.primitives.tests import make
from donna.workspaces.tests import make as workspace_make


def output_artifact(route: str | dict[str, object], message: VariableConfig) -> Artifact:
    workflow = machine_make.artifact_section(
        primary=True, meta=WorkflowMeta(vars={VariableName("pending"): VariableConfig()})
    )
    source = machine_make.artifact_section(
        id=make.section_id("start"),
        description="Agent message",
        meta=OutputMeta(
            allowed_transitions=[machine_make.SECONDARY_SECTION_ID],
            next_operation_id=AutomaticTransition.model_validate(route),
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


class TestOutput:
    @pytest.mark.parametrize(
        ("route", "bindings"),
        [
            ("next", {}),
            ({"id": "next", "inputs_from": {"message": "report"}}, {"message": "report"}),
        ],
    )
    def test_markdown_construct_meta__records_next_operation_transition(
        self, route: str | dict[str, object], bindings: dict[str, str]
    ) -> None:
        result = Output().markdown_construct_meta(
            artifact_id=machine_make.ARTIFACT_ID,
            source=workspace_make.section_source(),
            section_config=OutputConfig.model_validate(
                {"id": "start", "kind": "donna.lib.output", "fsm_mode": "start", "next_operation_id": route}
            ),
            description="message",
        )

        assert result.is_ok()
        meta = result.unwrap()
        assert isinstance(meta, OutputMeta)
        assert meta.fsm_mode == FsmMode.start
        assert meta.next_operation_id is not None
        assert meta.next_operation_id.id == make.section_id("next")
        assert meta.next_operation_id.inputs_from == bindings
        assert meta.allowed_transitions == [make.section_id("next")]

    def test_markdown_construct_meta__allows_missing_next_operation_for_validation(self) -> None:
        result = Output().markdown_construct_meta(
            artifact_id=machine_make.ARTIFACT_ID,
            source=workspace_make.section_source(),
            section_config=OutputConfig(
                id=make.section_id("start"),
                kind=make.primitive_kind("donna.primitives.sections.output.Output"),
            ),
            description="message",
        )

        assert result.is_ok()
        meta = result.unwrap()
        assert isinstance(meta, OutputMeta)
        assert meta.next_operation_id is None
        assert meta.allowed_transitions == []

    def test_validate_section__requires_next_operation(self) -> None:
        artifact = machine_make.artifact(
            [
                machine_make.artifact_section(
                    id=make.section_id("start"),
                    kind=make.primitive_kind("donna.primitives.sections.text.Text"),
                    meta=OutputMeta(allowed_transitions=[], next_operation_id=None),
                )
            ]
        )

        result = Output().validate_section(artifact, make.section_id("start"))

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], OutputMissingNextOperation)

    @pytest.mark.parametrize("route", ["next", {"id": "next", "inputs_from": {"message": "stdout"}}])
    def test_validate_section__rejects_missing_binding_or_script_stream(self, route: str | dict[str, object]) -> None:
        artifact = output_artifact(route, VariableConfig())

        [error] = Output().validate_section(artifact, make.section_id("start")).unwrap_err()

        assert isinstance(error, InvalidTransitionBinding)
        assert error.section_id == make.section_id("start")
        assert error.destination_id == machine_make.SECONDARY_SECTION_ID
        assert error.field == "next_operation_id"
        assert error.input_name == VariableName("message")

    def test_execute_section__bare_id_emits_message_and_applies_destination_default(self) -> None:
        emitter = FakeOutputEmitter()
        artifact = output_artifact("next", VariableConfig(default="ready"))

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
        route: dict[str, object] = {"id": "next", "inputs_from": {"message": "pending"}}
        artifact = output_artifact(route, VariableConfig(default="ready"))
        unit = machine_make.work_unit(operation_id=make.operation_id("start"))

        with output.scope(emitter):
            result = Output().execute_section(machine_make.task(), unit, artifact, make.section_id("start"))

        [error] = result.unwrap_err()
        assert isinstance(error, UnassignedTransitionSource)
        assert error.field == "next_operation_id"
        assert error.variable_name == VariableName("pending")
        assert emitter.cells == []

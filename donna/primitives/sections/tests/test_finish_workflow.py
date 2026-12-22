import pytest
from llm_tool_cli.output import output
from llm_tool_cli.protocol.logic_cells import ContentCell
from pydantic import ValidationError

from donna.context.tests.helpers import FakeOutputEmitter
from donna.machine.changes import ChangeFinishTask
from donna.machine.operations import FsmMode, OperationMeta
from donna.machine.tests import make as machine_make
from donna.primitives.sections.finish_workflow import FinishWorkflow, FinishWorkflowConfig
from donna.primitives.tests import make
from donna.workspaces.tests import make as workspace_make


class TestFinishWorkflowConfig:
    def test_model_validate__rejects_action_hints(self) -> None:
        with pytest.raises(ValidationError) as caught:
            FinishWorkflowConfig.model_validate({"id": "done", "kind": "donna.lib.finish", "hints": ["rules"]})

        [error] = caught.value.errors()
        assert error["loc"] == ("hints",)

    @pytest.mark.parametrize("options", [{}, {"fsm_mode": "final"}])
    def test_model_validate__returns_typed_final_mode(self, options: dict[str, str]) -> None:
        config = FinishWorkflowConfig.model_validate({"id": "done", "kind": "donna.lib.finish", **options})

        assert isinstance(config.fsm_mode, FsmMode)
        assert config.fsm_mode == FsmMode.final

    @pytest.mark.parametrize("mode", ["start", "normal", "unknown"])
    def test_model_validate__rejects_non_final_modes(self, mode: str) -> None:
        with pytest.raises(ValidationError) as caught:
            FinishWorkflowConfig.model_validate({"id": "done", "kind": "donna.lib.finish", "fsm_mode": mode})

        [error] = caught.value.errors()
        assert error["loc"] == ("fsm_mode",)


class TestFinishWorkflow:
    def test_markdown_construct_meta__creates_final_operation_without_transitions(self) -> None:
        result = FinishWorkflow().markdown_construct_meta(
            artifact_id=machine_make.ARTIFACT_ID,
            source=workspace_make.section_source(),
            section_config=FinishWorkflowConfig(
                id=make.section_id("done"),
                kind=make.primitive_kind("donna.primitives.sections.finish_workflow.FinishWorkflow"),
            ),
            description="done",
        )

        assert result.is_ok()
        meta = result.unwrap()
        assert isinstance(meta, OperationMeta)
        assert meta.fsm_mode == FsmMode.final
        assert meta.allowed_transitions == []

    def test_execute_section__emits_message_and_finishes_task(self) -> None:
        emitter = FakeOutputEmitter()
        artifact = machine_make.artifact(
            [
                machine_make.artifact_section(
                    id=make.section_id("done"),
                    kind=make.primitive_kind("donna.primitives.sections.finish_workflow.FinishWorkflow"),
                    description="Finished",
                    meta=OperationMeta(fsm_mode=FsmMode.final, allowed_transitions=[]),
                )
            ]
        )

        with output.scope(emitter):
            result = FinishWorkflow().execute_section(
                machine_make.task(), machine_make.work_unit(), artifact, make.section_id("done")
            )

        assert result.is_ok()
        cell = emitter.cells[0]
        assert isinstance(cell, ContentCell)
        assert cell.kind == "info"
        assert cell.content == "Finished"
        change = result.unwrap()[0]
        assert isinstance(change, ChangeFinishTask)
        assert change.task_id == machine_make.TASK_ID

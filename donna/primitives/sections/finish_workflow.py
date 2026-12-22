from typing import TYPE_CHECKING, ClassVar, Literal, cast

from llm_tool_cli.core.result import Ok, Result, unwrap_to_error
from llm_tool_cli.output import output
from llm_tool_cli.protocol import cell_shortcuts

from donna.domain.artifact_ids import ArtifactId
from donna.domain.ids import SectionId
from donna.machine.artifacts import Artifact, ArtifactSectionConfig, ArtifactSectionMeta
from donna.machine.operations import FsmMode, OperationConfig, OperationKind, OperationMeta
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin, TaskVariableCollector
from donna.workspaces import markdown

if TYPE_CHECKING:
    from donna.machine.changes import Change
    from donna.machine.tasks import Task, WorkUnit


class FinishWorkflowConfig(OperationConfig):
    fsm_mode: Literal[FsmMode.final] = FsmMode.final


class FinishWorkflow(MarkdownTailSectionMixin, OperationKind):
    @unwrap_to_error
    def execute_section(
        self, task: "Task", unit: "WorkUnit", artifact: Artifact, section_id: SectionId
    ) -> Result[list["Change"]]:
        from donna.machine.changes import ChangeFinishTask

        operation = artifact.get_section(section_id).unwrap()
        info = cell_shortcuts.info(operation.description)
        output.get().emit([info]).unwrap()

        return Ok([ChangeFinishTask(task_id=task.id)])

    config_class: ClassVar[type[FinishWorkflowConfig]] = FinishWorkflowConfig

    def markdown_construct_meta(
        self,
        artifact_id: "ArtifactId",
        source: markdown.SectionSource,
        section_config: ArtifactSectionConfig,
        description: str,
        primary: bool = False,
    ) -> Result[ArtifactSectionMeta]:
        finish_config = cast(FinishWorkflowConfig, section_config)

        return Ok(
            OperationMeta(
                fsm_mode=finish_config.fsm_mode,
                vars=finish_config.vars,
                inputs=finish_config.contract.inputs,
                referenced_variables=TaskVariableCollector.from_tokens(*source.analysis_source.tokens).names(),
                allowed_transitions=[],
            )
        )

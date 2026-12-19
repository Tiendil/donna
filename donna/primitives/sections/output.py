from typing import TYPE_CHECKING, ClassVar, cast

from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.output import output
from llm_tool_cli.protocol import cell_shortcuts

from donna.domain.artifact_ids import ArtifactId, artifact_section_id, split_artifact_section_id
from donna.domain.ids import SectionId
from donna.machine.artifacts import Artifact, ArtifactSectionConfig, ArtifactSectionMeta
from donna.machine.errors import ArtifactValidationError
from donna.machine.operations import OperationConfig, OperationKind, OperationMeta
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin
from donna.workspaces import markdown

if TYPE_CHECKING:
    from donna.machine.changes import Change
    from donna.machine.tasks import Task, WorkUnit


class OutputMissingNextOperation(ArtifactValidationError):
    code: str = "donna.workflows.output_missing_next_operation_id"
    message: str = "Output operation `{error.section_id}` must define `next_operation_id`."
    ways_to_fix: list[str] = [
        'Add `next_operation_id = "<next_operation_id>"` to the operation config block.',
    ]


class OutputConfig(OperationConfig):
    next_operation_id: SectionId | None = None


class OutputMeta(OperationMeta):
    next_operation_id: SectionId | None = None


class Output(MarkdownTailSectionMixin, OperationKind):
    config_class: ClassVar[type[OutputConfig]] = OutputConfig

    def markdown_construct_meta(
        self,
        artifact_id: "ArtifactId",
        source: markdown.SectionSource,
        section_config: ArtifactSectionConfig,
        description: str,
        primary: bool = False,
    ) -> Result[ArtifactSectionMeta]:
        output_config = cast(OutputConfig, section_config)

        allowed_transitions: set[SectionId] = set()
        if output_config.next_operation_id is not None:
            allowed_transitions.add(output_config.next_operation_id)

        return Ok(
            OutputMeta(
                fsm_mode=output_config.fsm_mode,
                vars=output_config.vars,
                inputs=output_config.contract.inputs,
                allowed_transitions=allowed_transitions,
                next_operation_id=output_config.next_operation_id,
            )
        )

    @unwrap_to_error
    def execute_section(
        self, task: "Task", unit: "WorkUnit", artifact: Artifact, section_id: SectionId
    ) -> Result[list["Change"]]:
        from donna.machine.changes import ChangeAddWorkUnit

        operation = artifact.get_section(section_id).unwrap()
        meta = cast(OutputMeta, operation.meta)

        info = cell_shortcuts.info(operation.description)
        output.get().emit([info]).unwrap()

        next_operation_id = meta.next_operation_id
        assert next_operation_id is not None
        operation_parts = split_artifact_section_id(unit.operation_id)
        assert operation_parts is not None
        full_operation_id = artifact_section_id(operation_parts.artifact_id, next_operation_id)

        return Ok([ChangeAddWorkUnit(task_id=task.id, operation_id=full_operation_id)])

    def validate_section(self, artifact: Artifact, section_id: SectionId) -> Result[None]:
        section = artifact.get_section(section_id).unwrap()
        meta = cast(OutputMeta, section.meta)

        if meta.next_operation_id is None:
            return Err([OutputMissingNextOperation(artifact_id=artifact.id, section_id=section_id)])

        return Ok(None)

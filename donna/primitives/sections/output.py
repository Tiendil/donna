from typing import TYPE_CHECKING, ClassVar, cast

from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.output import output
from llm_tool_cli.protocol import cell_shortcuts

from donna.domain.artifact_ids import ArtifactId
from donna.domain.ids import SectionId
from donna.machine.artifacts import Artifact, ArtifactSectionConfig, ArtifactSectionMeta, AutomaticTransition
from donna.machine.errors import ArtifactValidationError
from donna.machine.operations import (
    OperationConfig,
    OperationKind,
    OperationMeta,
    prepare_transition,
    validate_transition,
)
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin, TaskVariableCollector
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
    next_operation_id: AutomaticTransition | None = None


class OutputMeta(OperationMeta):
    next_operation_id: AutomaticTransition | None = None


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
        route = output_config.next_operation_id

        return Ok(
            OutputMeta(
                fsm_mode=output_config.fsm_mode,
                vars=output_config.vars,
                inputs=output_config.contract.inputs,
                referenced_variables=TaskVariableCollector.from_tokens(*source.analysis_source.tokens).names(),
                allowed_transitions=[route.id] if route is not None else [],
                next_operation_id=route,
            )
        )

    @unwrap_to_error
    def execute_section(
        self, task: "Task", unit: "WorkUnit", artifact: Artifact, section_id: SectionId
    ) -> Result[list["Change"]]:
        self.validate_section(artifact, section_id).unwrap()
        operation = artifact.get_section(section_id).unwrap()
        meta = cast(OutputMeta, operation.meta)
        assert meta.next_operation_id is not None
        changes = prepare_transition(
            artifact,
            task,
            unit.visit,
            ("next_operation_id", meta.next_operation_id),
            extra_sources={},
            workflow_updates={},
        ).unwrap()

        info = cell_shortcuts.info(operation.description)
        output.get().emit([info]).unwrap()

        return Ok(changes)

    @unwrap_to_error
    def validate_section(self, artifact: Artifact, section_id: SectionId) -> Result[None]:
        section = artifact.get_section(section_id).unwrap()
        meta = cast(OutputMeta, section.meta)

        if meta.next_operation_id is None:
            return Err([OutputMissingNextOperation(artifact_id=artifact.id, section_id=section_id)])

        return validate_transition(artifact, section, ("next_operation_id", meta.next_operation_id), extra_sources={})

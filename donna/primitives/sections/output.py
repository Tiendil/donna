from typing import TYPE_CHECKING, ClassVar, cast

import pydantic
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.output import output
from llm_tool_cli.protocol import cell_shortcuts

from donna.domain.artifact_ids import ArtifactId
from donna.domain.ids import SectionId
from donna.machine.artifacts import Artifact, ArtifactSectionConfig, ArtifactSectionMeta
from donna.machine.calls import QuotedOperationCall
from donna.machine.errors import ArtifactValidationError
from donna.machine.operations import (
    OperationConfig,
    OperationMeta,
    Transition,
    validate_operation_transitions,
)
from donna.machine.primitives import Primitive
from donna.machine.state_transitions import prepare_transition
from donna.presentation import OperationDiagramConfig, Shape
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin
from donna.workspaces import markdown

if TYPE_CHECKING:
    from donna.machine.changes import Change
    from donna.machine.tasks import Task, WorkUnit


class OutputMissingNextOperation(ArtifactValidationError):
    code: str = "donna.workflows.output_missing_next_operation_id"
    message: str = "Output operation `{error.section_id}` must define `next`."
    ways_to_fix: list[str] = [
        'Add a call such as `next = "finish()"` to the operation config block.',
    ]


class OutputDiagramConfig(OperationDiagramConfig):
    shape: Shape = Shape.parallelogram


class OutputConfig(OperationConfig):
    diagram: OutputDiagramConfig = pydantic.Field(default_factory=OutputDiagramConfig)
    next: QuotedOperationCall | None = None


class Output(MarkdownTailSectionMixin, Primitive):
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
        if output_config.next is None:
            return Err([OutputMissingNextOperation(artifact_id=artifact_id, section_id=output_config.id)])

        return Ok(
            OperationMeta(
                fsm_mode=output_config.fsm_mode,
                vars=output_config.vars,
                inputs=output_config.contract.inputs,
                referenced_variables=markdown.variable_references(*source.analysis.body),
                allowed_transitions=[Transition.automatic("next", output_config.next)],
            )
        )

    @unwrap_to_error
    def execute_section(
        self, task: "Task", unit: "WorkUnit", artifact: Artifact, section_id: SectionId
    ) -> Result[list["Change"]]:
        operation = artifact.get_section(section_id).unwrap()
        validate_operation_transitions(artifact, operation).unwrap()
        meta = cast(OperationMeta, operation.meta)
        [transition] = meta.allowed_transitions
        changes = prepare_transition(
            artifact,
            task,
            unit.visit,
            transition,
            extra_sources={},
            workflow_updates={},
        ).unwrap()

        info = cell_shortcuts.info(operation.description)
        output.get().emit([info]).unwrap()

        return Ok(changes)

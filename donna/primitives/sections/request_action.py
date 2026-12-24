from typing import TYPE_CHECKING, ClassVar, cast

import pydantic
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.protocol.logic_cells.base import LogicCell

from donna.domain.artifact_ids import ArtifactId
from donna.domain.ids import SectionId
from donna.domain.internal_ids import ActionRequestId
from donna.machine.action_requests import ActionRequest
from donna.machine.artifacts import Artifact, ArtifactSection, ArtifactSectionConfig, ArtifactSectionMeta
from donna.machine.caches import caches
from donna.machine.errors import ArtifactValidationError
from donna.machine.operations import (
    FlowRoute,
    FsmMode,
    OperationConfig,
    OperationMeta,
    SectionFlow,
    Transition,
    get_workflow_meta,
)
from donna.machine.primitives import Primitive
from donna.machine.tasks import Task, VariableValues, WorkUnit
from donna.machine.templates import ArtifactRenderContext, RenderMode
from donna.presentation import DiagramText, OperationDiagramConfig, Shape
from donna.primitives.sections.hint import (
    HintMeta,
    HintReferences,
    UnassignedHintVariable,
    UniqueHintIds,
    resolve_hint_references,
)
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin
from donna.protocol import HintCell
from donna.workspaces import markdown

if TYPE_CHECKING:
    from donna.machine.changes import Change


class UnknownDiagramChoice(ArtifactValidationError):
    code: str = "donna.workflows.unknown_diagram_choice"
    message: str = "Section `{error.section_id}` has no destination for `diagram.choices.{error.choice}`."
    ways_to_fix: list[str] = ["Use a local destination ID from a `goto` in this request."]
    choice: SectionId


class RequestActionDiagramConfig(OperationDiagramConfig):
    shape: Shape = Shape.rounded
    choices: dict[SectionId, DiagramText] = pydantic.Field(default_factory=dict)

    def choice_labels(self) -> dict[SectionId, str]:
        return self.choices


class RequestActionConfig(OperationConfig):
    diagram: RequestActionDiagramConfig = pydantic.Field(default_factory=RequestActionDiagramConfig)
    hints: UniqueHintIds = pydantic.Field(default_factory=list)

    @pydantic.field_validator("fsm_mode", mode="after")
    @classmethod
    def validate_fsm_mode(cls, v: FsmMode) -> FsmMode:
        if v == FsmMode.final:
            raise ValueError("RequestAction operation cannot have 'final' fsm_mode")

        return v


class RequestActionMeta(OperationMeta, HintReferences):
    """Hints selected by this operation supplement the workflow's hints."""


@unwrap_to_error
def resolve_action_hints(
    artifact: Artifact, operation: ArtifactSection, values: VariableValues
) -> Result[list[ArtifactSection]]:
    """Check selected hints before issuing a request and again when redisplaying it."""
    primary = artifact.primary_section().unwrap()
    workflow = get_workflow_meta(primary).unwrap()
    hints = resolve_hint_references(artifact, primary, operation).unwrap()

    for hint in hints:
        assert isinstance(hint.meta, HintMeta)
        hint.meta.validate_declarations(artifact.id, hint.id, workflow.vars).unwrap()
        for name in hint.meta.referenced_variables:
            if name not in values:
                error = UnassignedHintVariable(
                    artifact_id=artifact.id, section_id=operation.id, hint_id=hint.id, variable_name=name
                )
                return Err([error])
    return Ok(hints)


class RequestAction(MarkdownTailSectionMixin, Primitive):
    config_class: ClassVar[type[RequestActionConfig]] = RequestActionConfig

    @unwrap_to_error
    def describe_control_flow(self, artifact: Artifact, section_id: SectionId) -> Result[SectionFlow]:
        section = artifact.get_section(section_id).unwrap()
        assert isinstance(section.meta, RequestActionMeta)
        hints = resolve_hint_references(artifact, section).unwrap()
        routes = [FlowRoute(transition=route) for route in section.meta.allowed_transitions]
        return Ok(SectionFlow(routes=routes, hints=[hint.id for hint in hints]))

    def markdown_construct_meta(
        self,
        artifact_id: "ArtifactId",
        source: markdown.SectionSource,
        section_config: ArtifactSectionConfig,
        description: str,
        primary: bool = False,
    ) -> Result[ArtifactSectionMeta]:
        request_config = cast(RequestActionConfig, section_config)
        destinations = dict.fromkeys(
            destination for analysis in source.analysis.body for destination in analysis.transitions
        )
        for choice in request_config.diagram.choices:
            if choice not in destinations:
                return Err(
                    [UnknownDiagramChoice(artifact_id=artifact_id, section_id=request_config.id, choice=choice)]
                )

        return Ok(
            RequestActionMeta(
                hints=frozenset(request_config.hints),
                fsm_mode=request_config.fsm_mode,
                vars=request_config.vars,
                inputs=request_config.contract.inputs,
                referenced_variables=markdown.variable_references(*source.analysis.body),
                allowed_transitions=[
                    Transition(destination_id=destination, field="transitions", inputs_from=None)
                    for destination in destinations
                ],
            )
        )

    @unwrap_to_error
    def validate_section(self, artifact: Artifact, section_id: SectionId) -> Result[None]:
        resolve_hint_references(artifact, artifact.get_section(section_id).unwrap()).unwrap()
        return Ok(None)

    @unwrap_to_error
    def supplementary_action_request_cells(
        self, task: Task, artifact: Artifact, section_id: SectionId, request_id: ActionRequestId
    ) -> Result[list[LogicCell]]:
        """Refresh hints using the issuing task's workflow values after the visit has ended."""
        # A template can select different hints once it has the issuing task.
        if any(isinstance(section.meta, HintMeta) for section in artifact.sections):
            context = ArtifactRenderContext(primary_mode=RenderMode.execute, current_task=task)
            artifact = caches.get().artifacts.load(artifact.id, context).unwrap()

        operation = artifact.get_section(section_id).unwrap()
        hints = resolve_action_hints(artifact, operation, task.variables).unwrap()
        return Ok(
            [
                HintCell(
                    artifact_id=artifact.id,
                    hint_id=hint.id,
                    action_request_ids=(request_id,),
                    title=hint.title,
                    content=hint.description,
                )
                for hint in hints
            ]
        )

    @unwrap_to_error
    def execute_section(
        self, task: Task, unit: WorkUnit, artifact: Artifact, section_id: SectionId
    ) -> Result[list["Change"]]:
        from donna.machine.changes import ChangeAddActionRequest

        operation = artifact.get_section(section_id).unwrap()
        resolve_action_hints(artifact, operation, task.variables).unwrap()
        request = ActionRequest.build(
            title=operation.title, request=operation.description, operation_id=unit.visit.operation_id, task_id=task.id
        )

        return Ok([ChangeAddActionRequest(action_request=request)])

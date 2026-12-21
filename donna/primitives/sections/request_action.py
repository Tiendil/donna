import re
from typing import TYPE_CHECKING, ClassVar, Self, cast

import pydantic
from llm_tool_cli.core.result import Ok, Result, unwrap_to_error
from markdown_it.token import Token

from donna.domain.artifact_ids import ArtifactId
from donna.domain.ids import SectionId
from donna.machine.action_requests import ActionRequest
from donna.machine.artifacts import Artifact, ArtifactSectionConfig, ArtifactSectionMeta
from donna.machine.operations import FsmMode, OperationConfig, OperationKind, OperationMeta, Transition
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin, TaskVariableCollector
from donna.workspaces import markdown

if TYPE_CHECKING:
    from donna.machine.changes import Change
    from donna.machine.tasks import Task, WorkUnit


class TransitionCollector:
    """Collect distinct local destinations in order of first goto in the analyzed request body."""

    __slots__ = ("_destinations",)

    def __init__(self) -> None:
        self._destinations: dict[SectionId, None] = {}

    @classmethod
    def from_tokens(cls, *values: Token) -> Self:
        collector = cls()
        collector.push_tokens(*values)
        return collector

    def push_tokens(self, *values: Token) -> None:
        # Formatting the body as Markdown can escape underscores in destination ids.
        self.push_texts(*(token.content for token in values))

    def push_texts(self, *values: str) -> None:
        for text in values:
            for name in re.findall(r"\$\$donna\s+goto\s+([a-zA-Z0-9_\-./:]+)\s+donna\$\$", text):
                self._destinations[SectionId(name)] = None

    def destinations(self) -> list[SectionId]:
        return list(self._destinations)


class RequestActionConfig(OperationConfig):
    @pydantic.field_validator("fsm_mode", mode="after")
    @classmethod
    def validate_fsm_mode(cls, v: FsmMode) -> FsmMode:
        if v == FsmMode.final:
            raise ValueError("RequestAction operation cannot have 'final' fsm_mode")

        return v


class RequestAction(MarkdownTailSectionMixin, OperationKind):
    config_class: ClassVar[type[RequestActionConfig]] = RequestActionConfig

    def markdown_construct_meta(
        self,
        artifact_id: "ArtifactId",
        source: markdown.SectionSource,
        section_config: ArtifactSectionConfig,
        description: str,
        primary: bool = False,
    ) -> Result[ArtifactSectionMeta]:
        request_config = cast(RequestActionConfig, section_config)
        tokens = source.analysis_source.tokens

        return Ok(
            OperationMeta(
                fsm_mode=request_config.fsm_mode,
                vars=request_config.vars,
                inputs=request_config.contract.inputs,
                referenced_variables=TaskVariableCollector.from_tokens(*tokens).names(),
                allowed_transitions=[
                    Transition(destination_id=destination, field="goto", inputs_from=None)
                    for destination in TransitionCollector.from_tokens(*tokens).destinations()
                ],
            )
        )

    @unwrap_to_error
    def execute_section(
        self, task: "Task", unit: "WorkUnit", artifact: Artifact, section_id: SectionId
    ) -> Result[list["Change"]]:
        from donna.machine.changes import ChangeAddActionRequest

        operation = artifact.get_section(section_id).unwrap()
        request = ActionRequest.build(
            title=operation.title, request=operation.description, operation_id=unit.visit.operation_id, task_id=task.id
        )

        return Ok([ChangeAddActionRequest(action_request=request)])

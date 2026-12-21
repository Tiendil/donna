import re
from typing import TYPE_CHECKING, ClassVar, cast

import pydantic
from llm_tool_cli.core.result import Ok, Result, unwrap_to_error

from donna.domain import errors as domain_errors
from donna.domain.artifact_ids import ArtifactId
from donna.domain.ids import SectionId
from donna.machine.action_requests import ActionRequest
from donna.machine.artifacts import Artifact, ArtifactSectionConfig, ArtifactSectionMeta
from donna.machine.operations import FsmMode, OperationConfig, OperationKind, OperationMeta
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin, TaskVariableCollector
from donna.workspaces import markdown

if TYPE_CHECKING:
    from donna.machine.changes import Change
    from donna.machine.tasks import Task, WorkUnit


def extract_transitions(text: str) -> list[SectionId]:
    """Return each local destination once, in order of its first goto in analysis Markdown."""
    pattern = r"\$\$donna\s+goto\s+([a-zA-Z0-9_\-./:]+)\s+donna\$\$"
    matches = re.findall(pattern, text)

    transitions: list[SectionId] = []

    for match in dict.fromkeys(matches):
        transition_result = SectionId.parse(match)
        if transition_result.is_err():
            raise domain_errors.InvalidIdentifier(details={"value": match})
        transitions.append(transition_result.unwrap())

    return transitions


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
        analysis = source.analysis_source.as_markdown(with_title=False)

        return Ok(
            OperationMeta(
                fsm_mode=request_config.fsm_mode,
                vars=request_config.vars,
                inputs=request_config.contract.inputs,
                referenced_variables=TaskVariableCollector.from_tokens(*source.analysis_source.tokens).names(),
                allowed_transitions=extract_transitions(analysis),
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

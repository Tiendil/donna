from collections.abc import Mapping
from typing import TYPE_CHECKING, ClassVar, cast

import pydantic
from llm_tool_cli.core.errors import EnvironmentErrors, FieldValidationError
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error

from donna.core import errors as core_errors
from donna.domain.artifact_ids import ArtifactId, artifact_section_id
from donna.domain.entities import VariableDeclaration, VariableType, VariableTypeName
from donna.domain.ids import SectionId, VariableName
from donna.domain.variable_types import BUILTIN_TYPES, StringType
from donna.machine.artifacts import Artifact, ArtifactSection, ArtifactSectionConfig, ArtifactSectionMeta
from donna.machine.errors import ArtifactValidationError
from donna.machine.operations import FsmMode, OperationMeta
from donna.machine.primitives import Primitive
from donna.workspaces import markdown
from donna.workspaces.markdown_parser import MarkdownSectionMixin

if TYPE_CHECKING:
    from donna.machine.changes import Change
    from donna.machine.tasks import Task, WorkUnit


class InternalError(core_errors.InternalError):
    """Base class for internal errors in donna.primitives.artifacts.workflow."""


class UnknownVariableType(core_errors.EnvironmentError):
    code: str = "donna.workflows.unknown_variable_type"
    message: str = "Unknown variable type `{error.variable_type}`."
    ways_to_fix: list[str] = [f"Use one of {', '.join(BUILTIN_TYPES)}."]
    variable_type: VariableTypeName


class WorkflowVariablesOutsideH1(ArtifactValidationError):
    code: str = "donna.workflows.variables_outside_h1"
    message: str = "Section `{error.section_id}` declares `vars` outside the workflow's H1 section."
    ways_to_fix: list[str] = ["Move the `vars` table to the H1 config block."]


class WrongStartOperation(ArtifactValidationError):
    code: str = "donna.workflows.wrong_start_operation"
    message: str = "Can not find the start operation `{error.start_operation_id}` in the workflow."
    ways_to_fix: list[str] = ["Ensure that the artifact contains the section with the specified start operation ID."]
    start_operation_id: SectionId


class StartOperationMissing(ArtifactValidationError):
    code: str = "donna.workflows.start_operation_missing"
    message: str = "Workflow section `{error.section_id}` does not define a start operation and has no tail sections."
    ways_to_fix: list[str] = [
        "Add at least one H2 operation section.",
        "Set `start_operation_id` explicitly in the workflow H1 config block.",
    ]


class SectionIsNotAnOperation(ArtifactValidationError):
    code: str = "donna.workflows.section_is_not_an_operation"
    message: str = "Section `{error.workflow_section_id}` is not an operation and cannot be part of the workflow."
    ways_to_fix: list[str] = ["Ensure that the section has a kind of one of operation primitives."]
    workflow_section_id: SectionId


class WorkflowSectionNotWorkflow(ArtifactValidationError):
    code: str = "donna.workflows.section_not_workflow"
    message: str = "Section `{error.section_id}` is not a workflow section."
    ways_to_fix: list[str] = ["Ensure the section uses the workflow primitive and includes workflow metadata."]


class FinalOperationHasTransitions(ArtifactValidationError):
    code: str = "donna.workflows.final_operation_has_transitions"
    message: str = "Final operation `{error.workflow_section_id}` should not have outgoing transitions."
    ways_to_fix: list[str] = [
        "Approach A: Remove all outgoing transitions from this operation.",
        "Approach B: Change the `fsm_mode` of this operation from `final` to `normal`",
        "Approach C: Remove the `fsm_mode` setting from this operation, as `normal` is the default.",
    ]
    workflow_section_id: SectionId


class NoOutgoingTransitions(ArtifactValidationError):
    code: str = "donna.workflows.no_outgoing_transitions"
    message: str = (
        "Operation `{error.workflow_section_id}` must have at least one outgoing transition or be marked as final."
    )
    ways_to_fix: list[str] = [
        "Approach A: Add at least one outgoing transition from this operation.",
        "Approach B: Change the kind of this operation to `donna.lib.finish`",
        "Approach C: Mark this operation as final by setting its `fsm_mode` to `final`.",
    ]
    workflow_section_id: SectionId


def find_workflow_sections(start_operation_id: SectionId, artifact: Artifact) -> set[SectionId]:
    workflow_sections = set()
    to_visit = [start_operation_id]

    while to_visit:
        current = to_visit.pop()

        if current in workflow_sections:
            continue

        workflow_sections.add(current)

        section_result = artifact.get_section(current)
        if section_result.is_err():
            continue

        section = section_result.unwrap()

        if not isinstance(section.meta, OperationMeta):
            continue

        to_visit.extend(section.meta.allowed_transitions)

    return workflow_sections


class VariableConfig(VariableDeclaration[object]):
    """Resolve the TOML type name before the declaration parses its default."""

    type: VariableType[object] = pydantic.Field(default=StringType.name, validate_default=True)

    @pydantic.field_validator("type", mode="before")
    @classmethod
    def resolve_type(cls, value: object) -> object:
        if not isinstance(value, str):
            raise ValueError("The variable type must be a string.")

        name = VariableTypeName(value)
        variable_type = BUILTIN_TYPES.get(name)
        if variable_type is None:
            raise FieldValidationError(UnknownVariableType(variable_type=name))
        return variable_type


class WorkflowConfig(ArtifactSectionConfig):
    start_operation_id: SectionId | None = None
    vars: dict[VariableName, VariableConfig] = pydantic.Field(default_factory=dict)


class WorkflowMeta(ArtifactSectionMeta):
    """Declarations can have different value types. Only format values parsed by the corresponding type."""

    start_operation_id: SectionId | None = None
    vars: Mapping[VariableName, VariableDeclaration[object]] = pydantic.Field(default_factory=dict)


class Workflow(MarkdownSectionMixin, Primitive):
    config_class: ClassVar[type[WorkflowConfig]] = WorkflowConfig

    def markdown_construct_meta(
        self,
        artifact_id: ArtifactId,
        source: markdown.SectionSource,
        section_config: ArtifactSectionConfig,
        description: str,
        primary: bool = False,
    ) -> Result[ArtifactSectionMeta]:
        workflow_config = cast(WorkflowConfig, section_config)
        if source.level != markdown.SectionLevel.h1 and "vars" in workflow_config.model_fields_set:
            return Err([WorkflowVariablesOutsideH1(artifact_id=artifact_id, section_id=workflow_config.id)])

        return Ok(WorkflowMeta(start_operation_id=workflow_config.start_operation_id, vars=workflow_config.vars))

    @unwrap_to_error
    def execute_section(
        self, task: "Task", unit: "WorkUnit", artifact: Artifact, section_id: SectionId
    ) -> Result[list["Change"]]:
        from donna.machine.changes import ChangeAddWorkUnit

        section = artifact.get_section(section_id).unwrap()
        start_operation_id = self._resolve_start_operation_id(artifact, section).unwrap()
        full_id = artifact_section_id(artifact.id, start_operation_id)

        return Ok([ChangeAddWorkUnit(task_id=task.id, operation_id=full_id)])

    def _resolve_start_operation_id(
        self,
        artifact: Artifact,
        section: ArtifactSection,
    ) -> Result[SectionId]:
        if not isinstance(section.meta, WorkflowMeta):
            return Err([WorkflowSectionNotWorkflow(artifact_id=artifact.id, section_id=section.id)])

        if section.meta.start_operation_id is not None:
            return Ok(section.meta.start_operation_id)

        for tail_section in artifact.sections:
            if tail_section.primary:
                continue

            return Ok(tail_section.id)

        return Err([StartOperationMissing(artifact_id=artifact.id, section_id=section.id)])

    @unwrap_to_error
    def validate_section(self, artifact: Artifact, section_id: SectionId) -> Result[None]:  # noqa: CCR001, CFQ001
        section = artifact.get_section(section_id).unwrap()
        start_operation_id = self._resolve_start_operation_id(artifact, section).unwrap()

        errors: EnvironmentErrors = []

        start_operation_result = artifact.get_section(start_operation_id)
        if start_operation_result.is_err():
            errors.extend(start_operation_result.unwrap_err())
            errors.append(
                WrongStartOperation(
                    artifact_id=artifact.id, section_id=section_id, start_operation_id=start_operation_id
                )
            )

        workflow_sections = find_workflow_sections(start_operation_id, artifact)

        for workflow_section_id in workflow_sections:
            workflow_section_result = artifact.get_section(workflow_section_id)
            if workflow_section_result.is_err():
                errors.extend(workflow_section_result.unwrap_err())
                continue
            workflow_section = workflow_section_result.unwrap()

            if isinstance(workflow_section.meta, WorkflowMeta):
                continue

            if not isinstance(workflow_section.meta, OperationMeta):
                errors.append(
                    SectionIsNotAnOperation(
                        artifact_id=artifact.id, section_id=section.id, workflow_section_id=workflow_section.id
                    )
                )
                continue

            if workflow_section.meta.fsm_mode == FsmMode.final and workflow_section.meta.allowed_transitions:
                errors.append(
                    FinalOperationHasTransitions(
                        artifact_id=artifact.id, section_id=section_id, workflow_section_id=workflow_section.id
                    )
                )
                continue

            if workflow_section.meta.fsm_mode == FsmMode.final:
                continue

            if not workflow_section.meta.allowed_transitions:
                errors.append(
                    NoOutgoingTransitions(
                        artifact_id=artifact.id, section_id=section_id, workflow_section_id=workflow_section.id
                    )
                )

        if errors:
            return Err(errors)

        return Ok(None)

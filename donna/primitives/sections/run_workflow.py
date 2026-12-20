from typing import ClassVar, cast

import pydantic
from llm_tool_cli.config.project import project_config
from llm_tool_cli.core.errors import error_scope
from llm_tool_cli.core.result import Ok, Result, unwrap_to_error
from llm_tool_cli.paths import PathInput

from donna.domain.artifact_ids import ArtifactId, artifact_section_id
from donna.domain.ids import SectionId, VariableName
from donna.machine.artifacts import Artifact, ArtifactSectionConfig, ArtifactSectionMeta, AutomaticTransition
from donna.machine.caches import caches
from donna.machine.changes import Change, ChangeStartWorkflow
from donna.machine.operations import (
    OperationConfig,
    OperationKind,
    WorkflowCallMeta,
    prepare_return_to_caller,
    validate_artifacts,
    validate_transition,
    validate_workflow_call,
)
from donna.machine.tasks import Task, WorkUnit
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin
from donna.workspaces import markdown
from donna.workspaces.paths import normalize_artifact_id


class RunWorkflowConfig(OperationConfig):
    workflow: str
    outputs_to: dict[VariableName, VariableName] = pydantic.Field(default_factory=dict)
    next_operation_id: AutomaticTransition

    @pydantic.field_validator("workflow")
    @classmethod
    def validate_workflow_path(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("A workflow path cannot contain a NUL character.")
        return value


class RunWorkflow(MarkdownTailSectionMixin, OperationKind):
    config_class: ClassVar[type[RunWorkflowConfig]] = RunWorkflowConfig

    @unwrap_to_error
    def markdown_construct_meta(
        self,
        artifact_id: ArtifactId,
        source: markdown.SectionSource,
        section_config: ArtifactSectionConfig,
        description: str,
        primary: bool = False,
    ) -> Result[ArtifactSectionMeta]:
        config = cast(RunWorkflowConfig, section_config)
        with error_scope(artifact_section_id(artifact_id, config.id), environment=True):
            workflow_id = normalize_artifact_id(
                config.workflow, PathInput(project_config.get().project_dir), relative_to=artifact_id
            ).unwrap()
        return Ok(
            WorkflowCallMeta(
                fsm_mode=config.fsm_mode,
                vars=config.vars,
                inputs=config.contract.inputs,
                allowed_transitions=[config.next_operation_id.id],
                workflow_id=workflow_id,
                outputs_to=config.outputs_to,
                next_operation_id=config.next_operation_id,
            )
        )

    @unwrap_to_error
    def validate_section(self, artifact: Artifact, section_id: SectionId) -> Result[None]:
        section = artifact.get_section(section_id).unwrap()
        meta = cast(WorkflowCallMeta, section.meta)
        return validate_transition(artifact, section, ("next_operation_id", meta.next_operation_id), extra_sources={})

    @unwrap_to_error
    def execute_section(
        self, task: Task, unit: WorkUnit, artifact: Artifact, section_id: SectionId
    ) -> Result[list[Change]]:
        self.validate_section(artifact, section_id).unwrap()
        section = artifact.get_section(section_id).unwrap()
        meta = cast(WorkflowCallMeta, section.meta)
        return_to = prepare_return_to_caller(artifact, section, task, unit.visit).unwrap()
        with error_scope(unit.visit.operation_id, environment=True):
            child = caches.get().artifacts.load_for_view(meta.workflow_id).unwrap()
            validate_workflow_call(artifact, section, child).unwrap()
            validate_artifacts([child]).unwrap()
        primary = child.primary_section().unwrap()
        start = ChangeStartWorkflow(
            primary_section_id=artifact_section_id(child.id, primary.id), inputs={}, return_to=return_to
        )
        return Ok([start])

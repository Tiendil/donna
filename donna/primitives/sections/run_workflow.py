from typing import ClassVar, cast

import pydantic
from llm_tool_cli.config.project import project_config
from llm_tool_cli.core.errors import error_scope
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.paths import PathInput

from donna.domain.artifact_ids import ArtifactId, artifact_section_id
from donna.domain.ids import SectionId, VariableName
from donna.machine.artifacts import (
    Artifact,
    ArtifactSection,
    ArtifactSectionConfig,
    ArtifactSectionMeta,
    AutomaticTransition,
)
from donna.machine.caches import caches
from donna.machine.changes import Change
from donna.machine.errors import RunWorkflowUnassignedInput
from donna.machine.operations import (
    OperationConfig,
    OperationKind,
    WorkflowCallMeta,
    prepare_return_to_caller,
    prepare_workflow_start,
    validate_transition,
    validate_workflow_call,
)
from donna.machine.tasks import Task, VariableValues, WorkUnit
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin, TaskVariableCollector
from donna.workspaces import markdown
from donna.workspaces.paths import normalize_artifact_id


class RunWorkflowConfig(OperationConfig):
    workflow: str
    inputs_from: dict[VariableName, VariableName] = pydantic.Field(default_factory=dict)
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
                referenced_variables=TaskVariableCollector.from_tokens(*source.analysis_source.tokens).names(),
                allowed_transitions=[config.next_operation_id.id],
                workflow_id=workflow_id,
                inputs_from=config.inputs_from,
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
            sources = task.variables | meta.local_values(unit.visit.variables)
            inputs = _workflow_inputs(section, sources).unwrap()
            start = prepare_workflow_start(child, inputs).unwrap()
        return Ok([start.replace(return_to=return_to)])


def _workflow_inputs(section: ArtifactSection, sources: VariableValues) -> Result[VariableValues]:
    meta = cast(WorkflowCallMeta, section.meta)
    inputs: VariableValues = {}
    for input_name, name in meta.inputs_from.items():
        value = sources.get(name)
        if value is None:
            missing = RunWorkflowUnassignedInput(
                artifact_id=section.artifact_id,
                section_id=section.id,
                workflow_id=meta.workflow_id,
                input_name=input_name,
                variable_name=name,
            )
            return Err([missing])
        inputs[input_name] = value
    return Ok(inputs)

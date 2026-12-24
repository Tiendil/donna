from typing import ClassVar, cast

import pydantic
from llm_tool_cli.config.project import project_config
from llm_tool_cli.core.errors import error_scope
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.paths import PathInput

from donna.domain.artifact_ids import ArtifactId, artifact_section_id
from donna.domain.ids import SectionId, VariableName
from donna.machine.artifacts import Artifact, ArtifactSection, ArtifactSectionConfig, ArtifactSectionMeta
from donna.machine.caches import caches
from donna.machine.calls import QuotedOperationCall, QuotedWorkflowCall
from donna.machine.changes import Change
from donna.machine.errors import RunWorkflowUnassignedInput
from donna.machine.operations import (
    FlowRoute,
    OperationConfig,
    SectionFlow,
    Transition,
    WorkflowCallMeta,
    get_workflow_meta,
    validate_workflow_call,
)
from donna.machine.primitives import Primitive
from donna.machine.state_transitions import prepare_return_to_caller, prepare_workflow_start
from donna.machine.tasks import Task, VariableValues, WorkUnit
from donna.presentation import OperationDiagramConfig, Shape
from donna.primitives.sections.tail_section import MarkdownTailSectionMixin
from donna.workspaces import markdown
from donna.workspaces.paths import normalize_artifact_id


class RunWorkflowDiagramConfig(OperationDiagramConfig):
    shape: Shape = Shape.subroutine


class RunWorkflowConfig(OperationConfig):
    diagram: RunWorkflowDiagramConfig = pydantic.Field(default_factory=RunWorkflowDiagramConfig)
    child: QuotedWorkflowCall
    capture: dict[VariableName, VariableName] = pydantic.Field(default_factory=dict)
    next: QuotedOperationCall


class RunWorkflow(MarkdownTailSectionMixin, Primitive):
    config_class: ClassVar[type[RunWorkflowConfig]] = RunWorkflowConfig

    @unwrap_to_error
    def describe_control_flow(self, artifact: Artifact, section_id: SectionId) -> Result[SectionFlow]:
        meta = artifact.get_section(section_id).unwrap().meta
        assert isinstance(meta, WorkflowCallMeta)
        [continuation] = meta.allowed_transitions
        return Ok(
            SectionFlow(
                routes=[FlowRoute(transition=continuation)],
                child=meta.workflow_id,
                inputs_from=dict(meta.inputs_from.items()),
                outputs_from=meta.outputs_from,
            )
        )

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
                config.child.path, PathInput(project_config.get().project_dir), relative_to=artifact_id
            ).unwrap()

        return Ok(
            WorkflowCallMeta(
                fsm_mode=config.fsm_mode,
                vars=config.vars,
                inputs=config.contract.inputs,
                referenced_variables=markdown.variable_references(*source.analysis.body),
                allowed_transitions=[Transition.automatic("next", config.next)],
                workflow_id=workflow_id,
                inputs_from=config.child.inputs_from,
                outputs_from=config.capture,
            )
        )

    @unwrap_to_error
    def execute_section(
        self, task: Task, unit: WorkUnit, artifact: Artifact, section_id: SectionId
    ) -> Result[list[Change]]:
        section = artifact.get_section(section_id).unwrap()
        meta = cast(WorkflowCallMeta, section.meta)
        with error_scope(unit.visit.operation_id, environment=True):
            child = caches.get().artifacts.load_for_view(meta.workflow_id).unwrap()
            validate_workflow_call(artifact, section, child).unwrap()
            child_meta = get_workflow_meta(child.primary_section().unwrap()).unwrap()
            return_to = prepare_return_to_caller(artifact, section, task, unit.visit, child_meta).unwrap()
            sources = task.variables | meta.local_values(unit.visit.variables)
            inputs = _workflow_inputs(section, sources).unwrap()
            start = prepare_workflow_start(child, inputs).unwrap()
        return Ok([start.replace(return_to=return_to)])


def _workflow_inputs(section: ArtifactSection, sources: VariableValues) -> Result[VariableValues]:
    meta = cast(WorkflowCallMeta, section.meta)
    inputs: VariableValues = {}
    for input_name, name in meta.inputs_from.items():
        # validate_workflow_call rejects child outputs before the child starts.
        assert isinstance(name, VariableName)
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

from collections.abc import Mapping
from typing import TYPE_CHECKING, ClassVar, cast

import pydantic
from llm_tool_cli.core.errors import EnvironmentErrors, FieldValidationError
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from pydantic_core import InitErrorDetails

from donna.core import errors as core_errors
from donna.domain.artifact_ids import ArtifactId
from donna.domain.ids import SectionId, VariableName
from donna.machine.artifacts import (
    Artifact,
    ArtifactSection,
    ArtifactSectionConfig,
    ArtifactSectionMeta,
    InputContractConfig,
    UniqueVariableNames,
    VariableConfig,
)
from donna.machine.calls import QuotedOperationCall
from donna.machine.errors import ArtifactValidationError, WorkflowSectionNotWorkflow
from donna.machine.operations import (
    FlowRoute,
    FsmMode,
    OperationMeta,
    SectionFlow,
    Transition,
    WorkflowCallMeta,
    WorkflowMeta,
    validate_operation_transitions,
    validate_transition,
)
from donna.machine.primitives import Primitive
from donna.machine.state_transitions import prepare_transition
from donna.presentation import DiagramPresentation
from donna.primitives.sections.hint import HintReferences, UniqueHintIds, resolve_hint_references
from donna.workspaces import markdown
from donna.workspaces.markdown_parser import MarkdownSectionMixin

if TYPE_CHECKING:
    from donna.machine.changes import Change
    from donna.machine.tasks import Task, WorkUnit


class InternalError(core_errors.InternalError):
    """Base class for internal errors in donna.primitives.artifacts.workflow."""


class UndeclaredWorkflowVariable(core_errors.EnvironmentError):
    code: str = "donna.workflows.undeclared_variable"
    message: str = "The workflow does not declare the variable `{error.variable_name}`."
    ways_to_fix: list[str] = ['Check the name or set `type` under `[vars."{error.variable_name}"]` in the H1 config.']
    variable_name: VariableName


class WorkflowOutsideH1(ArtifactValidationError):
    code: str = "donna.workflows.workflow_outside_h1"
    message: str = "H2 section `{error.section_title}` uses `donna.lib.workflow`, which is only valid on H1."
    ways_to_fix: list[str] = [
        "Set `kind` to an operation for a workflow step or to `donna.lib.text` for notes.",
        "If the H2 inherits its kind, check `defaults.tail_section_kind` in `donna.toml`.",
    ]
    section_title: str


class StartOperationMissing(ArtifactValidationError):
    code: str = "donna.workflows.start_operation_missing"
    message: str = "Workflow section `{error.section_id}` does not define a start operation and has no tail sections."
    ways_to_fix: list[str] = [
        "Add at least one H2 operation section.",
        "Set `start` explicitly in the workflow H1 config block.",
    ]


class FinalOperationHasTransitions(ArtifactValidationError):
    code: str = "donna.workflows.final_operation_has_transitions"
    message: str = "Final operation `{error.workflow_section_id}` has outgoing transitions."
    ways_to_fix: list[str] = [
        'If this operation continues the workflow, remove `fsm_mode = "final"`.',
        "For a terminal operation, use `donna.lib.finish` and remove its routing fields.",
    ]
    workflow_section_id: SectionId


class NoOutgoingTransitions(ArtifactValidationError):
    code: str = "donna.workflows.no_outgoing_transitions"
    message: str = (
        "Operation `{error.workflow_section_id}` must have at least one outgoing transition or be marked as final."
    )
    ways_to_fix: list[str] = [
        "Declare a transition to an H2 operation in this workflow.",
        "Use `donna.lib.finish` for a terminal operation or `donna.lib.text` for notes.",
    ]
    workflow_section_id: SectionId


class WorkflowContractConfig(InputContractConfig):
    outputs: UniqueVariableNames = pydantic.Field(default_factory=list)


class WorkflowConfig(ArtifactSectionConfig):
    start: QuotedOperationCall | None = None
    hints: UniqueHintIds = pydantic.Field(default_factory=list)
    vars: dict[VariableName, VariableConfig] = pydantic.Field(default_factory=dict)
    contract: WorkflowContractConfig = pydantic.Field(default_factory=WorkflowContractConfig)

    def resolve_diagram(self, title: str) -> DiagramPresentation:
        return self.diagram.resolve(title, is_endpoint=True)

    @pydantic.field_validator("contract")
    @classmethod
    def validate_variable_references(
        cls, contract: WorkflowContractConfig, info: pydantic.ValidationInfo[object]
    ) -> WorkflowContractConfig:
        # Pydantic validates vars first and omits it from info.data if a declaration failed.
        declarations = info.data.get("vars")
        if declarations is None:
            return contract

        errors = cls._undeclared_variable_errors("inputs", contract.inputs, declarations)
        errors.extend(cls._undeclared_variable_errors("outputs", contract.outputs, declarations))
        if errors:
            raise pydantic.ValidationError.from_exception_data(cls.__name__, errors)
        return contract

    @staticmethod
    def _undeclared_variable_errors(
        field: str, names: list[VariableName], declarations: Mapping[VariableName, VariableConfig]
    ) -> list[InitErrorDetails]:
        errors: list[InitErrorDetails] = []
        for index, name in enumerate(names):
            if name in declarations:
                continue

            error = UndeclaredWorkflowVariable(variable_name=name)
            errors.append(
                InitErrorDetails(
                    type="value_error", loc=(field, index), input=name, ctx={"error": FieldValidationError(error)}
                )
            )
        return errors


class BuiltinWorkflowMeta(WorkflowMeta, HintReferences):
    """The built-in workflow adds shared hints to the machine's workflow contract."""


class Workflow(MarkdownSectionMixin, Primitive):
    config_class: ClassVar[type[WorkflowConfig]] = WorkflowConfig

    @unwrap_to_error
    def describe_control_flow(self, artifact: Artifact, section_id: SectionId) -> Result[SectionFlow]:
        section = artifact.get_section(section_id).unwrap()
        start = self._resolve_start_transition(artifact, section).unwrap()
        hints = resolve_hint_references(artifact, section).unwrap()
        return Ok(SectionFlow(routes=[FlowRoute(transition=start)], hints=[h.id for h in hints]))

    def markdown_construct_section(
        self,
        artifact_id: ArtifactId,
        source: markdown.SectionSource,
        config: dict[str, object],
        primary: bool = False,
    ) -> Result[ArtifactSection]:
        if source.level != markdown.SectionLevel.h1:
            return Err([WorkflowOutsideH1(artifact_id=artifact_id, section_title=source.title or "<untitled>")])

        return super().markdown_construct_section(artifact_id, source, config, primary)

    def markdown_construct_meta(
        self,
        artifact_id: ArtifactId,
        source: markdown.SectionSource,
        section_config: ArtifactSectionConfig,
        description: str,
        primary: bool = False,
    ) -> Result[ArtifactSectionMeta]:
        workflow_config = cast(WorkflowConfig, section_config)
        return Ok(
            BuiltinWorkflowMeta(
                start=workflow_config.start,
                hints=frozenset(workflow_config.hints),
                vars=workflow_config.vars,
                inputs=workflow_config.contract.inputs,
                outputs=workflow_config.contract.outputs,
            )
        )

    @unwrap_to_error
    def execute_section(
        self, task: "Task", unit: "WorkUnit", artifact: Artifact, section_id: SectionId
    ) -> Result[list["Change"]]:
        section = artifact.get_section(section_id).unwrap()
        transition = self._resolve_start_transition(artifact, section).unwrap()
        validate_transition(artifact, section, transition).unwrap()
        return prepare_transition(artifact, task, unit.visit, transition, extra_sources={}, workflow_updates={})

    @staticmethod
    def _resolve_start_transition(artifact: Artifact, section: ArtifactSection) -> Result[Transition]:
        if not isinstance(section.meta, WorkflowMeta):
            return Err([WorkflowSectionNotWorkflow(artifact_id=artifact.id, section_id=section.id)])

        if section.meta.start is not None:
            return Ok(Transition.automatic("start", section.meta.start))

        first = next((tail for tail in artifact.sections if not tail.primary), None)
        if first is None:
            return Err([StartOperationMissing(artifact_id=artifact.id, section_id=section.id)])
        return Ok(Transition(destination_id=first.id, field="start", inputs_from={}))

    @unwrap_to_error
    def validate_section(self, artifact: Artifact, section_id: SectionId) -> Result[None]:
        section = artifact.get_section(section_id).unwrap()
        transition = self._resolve_start_transition(artifact, section).unwrap()

        workflow_meta = cast(WorkflowMeta, section.meta)
        resolve_hint_references(artifact, section).unwrap()
        self._validate_references(artifact, workflow_meta).unwrap()
        return self._validate_transitions(artifact, section, transition)

    @staticmethod
    @unwrap_to_error
    def _validate_references(artifact: Artifact, workflow_meta: WorkflowMeta) -> Result[None]:
        for section in artifact.sections:
            meta = section.meta
            if isinstance(meta, OperationMeta):
                meta.validate_variables(artifact.id, section.id, workflow_meta.vars).unwrap()
                meta.validate_body_references(artifact.id, section.id, workflow_meta.vars).unwrap()
        return Ok(None)

    @staticmethod
    def _validate_route_count(workflow: ArtifactSection, operation: ArtifactSection) -> Result[None]:
        meta = operation.meta
        assert isinstance(meta, OperationMeta)
        match meta.fsm_mode:
            case FsmMode.final if meta.allowed_transitions:
                error = FinalOperationHasTransitions(
                    artifact_id=workflow.artifact_id, section_id=workflow.id, workflow_section_id=operation.id
                )
                return Err([error])
            case FsmMode.normal | FsmMode.start if not meta.allowed_transitions:
                missing = NoOutgoingTransitions(
                    artifact_id=workflow.artifact_id, section_id=workflow.id, workflow_section_id=operation.id
                )
                return Err([missing])
        return Ok(None)

    @staticmethod
    def _validate_transitions(artifact: Artifact, workflow: ArtifactSection, start: Transition) -> Result[None]:
        errors: EnvironmentErrors = []
        errors.extend(validate_transition(artifact, workflow, start).err() or [])

        operations = (section for section in artifact.sections if isinstance(section.meta, OperationMeta))
        for operation in operations:
            errors.extend(Workflow._validate_route_count(workflow, operation).err() or [])
            # validate_workflow_call checks the continuation with the child's output declarations.
            if not isinstance(operation.meta, WorkflowCallMeta):
                errors.extend(validate_operation_transitions(artifact, operation).err() or [])

        if errors:
            return Err(errors)
        return Ok(None)

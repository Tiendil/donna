import enum
from collections.abc import Mapping, Sequence, Set

import pydantic
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import EnvironmentErrors, FieldValidationError
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error

from donna.domain.artifact_ids import artifact_section_id, split_artifact_section_id
from donna.domain.entities import VariableDeclaration, VariableType, VariableTypeName, VariableValue
from donna.domain.errors import InvalidVariableText
from donna.domain.ids import SectionId, VariableName
from donna.machine.artifacts import (
    Artifact,
    ArtifactSection,
    ArtifactSectionConfig,
    ArtifactSectionMeta,
    InputContractConfig,
    VariableConfig,
)
from donna.machine.changes import Change, ChangeAddWorkUnit, ChangeSetTaskVariable, ChangeStartWorkflow
from donna.machine.errors import (
    InvalidTransitionBinding,
    InvalidTransitionDestination,
    InvalidWorkflowInputValue,
    MissingWorkflowInput,
    UnassignedTransitionSource,
    UnexpectedWorkflowInput,
    WorkflowInputTypeMismatch,
    WorkflowSectionNotWorkflow,
)
from donna.machine.primitives import Primitive
from donna.machine.tasks import Task, VariableValues, WorkUnit

type VariableDeclarations = Mapping[VariableName, VariableDeclaration[object]]


class FsmMode(enum.StrEnum):
    start = "start"
    normal = "normal"
    final = "final"


class OperationKind(Primitive):
    pass


class AutomaticTransition(BaseEntity):
    id: SectionId
    inputs_from: dict[VariableName, VariableName]

    @pydantic.model_validator(mode="before")
    @classmethod
    def expand_bare_id(cls, value: object) -> object:
        if not isinstance(value, str):
            return value

        # Keep a malformed bare id's diagnostic on the routing field itself.
        section_id = SectionId.parse(value)
        if section_id.is_err():
            raise FieldValidationError(section_id.unwrap_err()[0])
        return {"id": section_id.unwrap(), "inputs_from": {}}


type NamedTransition = tuple[str, AutomaticTransition]


class VariableScopeMeta(ArtifactSectionMeta):
    """Variables declared by a section and inputs it accepts on entry."""

    vars: VariableDeclarations = pydantic.Field(default_factory=dict)
    inputs: list[VariableName] = pydantic.Field(default_factory=list)

    def bindings_to_check(
        self, destination_inputs: Sequence[VariableName], route: AutomaticTransition
    ) -> Mapping[VariableName, VariableName]:
        """Return the input-to-source mapping for validation. Only explicit bindings assign values."""
        return route.inputs_from

    def local_values(self, visit_values: VariableValues) -> VariableValues:
        """Return local sources for this transition. Workflow values live on the task."""
        return {}


class WorkflowMeta(VariableScopeMeta):
    """Declarations can have different value types. Only format values parsed by the corresponding type."""

    start_operation_id: AutomaticTransition | None = None
    outputs: list[VariableName] = pydantic.Field(default_factory=list)

    def bindings_to_check(
        self, destination_inputs: Sequence[VariableName], route: AutomaticTransition
    ) -> Mapping[VariableName, VariableName]:
        # At entry, unbound workflow inputs must already have startup values.
        implicit = {name: name for name in destination_inputs if name in self.vars}
        return implicit | route.inputs_from


class OperationConfig(ArtifactSectionConfig):
    fsm_mode: FsmMode = FsmMode.normal
    vars: dict[VariableName, VariableConfig] = pydantic.Field(default_factory=dict)
    contract: InputContractConfig = pydantic.Field(default_factory=InputContractConfig)


class OperationMeta(VariableScopeMeta):
    """Pass vars=config.vars and inputs=config.contract.inputs when building metadata for workflow validation."""

    fsm_mode: FsmMode = FsmMode.normal
    allowed_transitions: set[SectionId]

    def local_values(self, visit_values: VariableValues) -> VariableValues:
        return variable_defaults(self.vars) | visit_values


@unwrap_to_error
def _workflow_variables(artifact: Artifact) -> Result[VariableDeclarations]:
    primary = artifact.primary_section().unwrap().meta
    return Ok(primary.vars if isinstance(primary, WorkflowMeta) else {})


@unwrap_to_error
def validate_transition(
    artifact: Artifact,
    source: ArtifactSection,
    transition: NamedTransition,
    *,
    extra_sources: Mapping[VariableName, VariableTypeName],
) -> Result[None]:
    """Check a route from a section with VariableScopeMeta to an operation.

    The caller pairs the routing field name with its transition and supplies the types of any
    extra sources. Only operations can supply extra sources. Their names must be distinct
    from workflow and source operation variables.
    """
    field, route = transition
    target = artifact.get_section(route.id)
    destination = None if target.is_err() else target.unwrap().meta
    if not isinstance(destination, OperationMeta):
        error = InvalidTransitionDestination(
            artifact_id=artifact.id, section_id=source.id, field=field, destination_id=route.id
        )
        return Err([error])

    assert isinstance(source.meta, VariableScopeMeta)
    workflow_vars = _workflow_variables(artifact).unwrap()

    problems = {
        name: "This local input needs a binding in `inputs_from` or a default."
        for name in destination.inputs
        if name in destination.vars and destination.vars[name].default is None and name not in route.inputs_from
    }
    for name, variable in source.meta.bindings_to_check(destination.inputs, route).items():
        reason = _binding_problem(source.meta, destination, workflow_vars, extra_sources, name, variable)
        if reason is not None:
            problems[name] = reason

    if not problems:
        return Ok(None)

    errors: EnvironmentErrors = [
        InvalidTransitionBinding(
            artifact_id=artifact.id,
            section_id=source.id,
            field=field,
            destination_id=route.id,
            input_name=name,
            reason=reason,
        )
        for name, reason in problems.items()
    ]
    return Err(errors)


def _binding_problem(
    source: VariableScopeMeta,
    destination: OperationMeta,
    workflow_vars: VariableDeclarations,
    extra_sources: Mapping[VariableName, VariableTypeName],
    name: VariableName,
    variable: VariableName,
) -> str | None:
    if name not in destination.inputs:
        return "The destination must list this input in `contract.inputs`."
    target = destination.vars.get(name, workflow_vars.get(name))
    if target is None:
        return "The destination operation or workflow must declare this input."
    declared_here = source.vars.get(variable)
    declaration = workflow_vars.get(variable, declared_here)
    source_type = declaration.type.name if declaration is not None else extra_sources.get(variable)
    if source_type is None:
        return f"Source `{variable}` is not visible in the source section."
    if source_type != target.type.name:
        return f"Source `{variable}` has type `{source_type}` but this input has type `{target.type.name}`."
    if declared_here is not None and declared_here.default is None and variable not in source.inputs:
        return f"Give `{variable}` a default or list it in the source section's `contract.inputs` and supply a value."
    return None


def variable_defaults(declarations: VariableDeclarations) -> VariableValues:
    return {
        name: VariableValue(type=var.type, value=var.default)
        for name, var in declarations.items()
        if var.default is not None
    }


def _parse_workflow_input(
    name: VariableName, variable_type: VariableType[object], text: str
) -> Result[VariableValue[object]]:
    parsed = variable_type.parse_text(text)
    if parsed.is_ok():
        return Ok(VariableValue(type=variable_type, value=parsed.unwrap()))

    errors: EnvironmentErrors = []
    for error in parsed.unwrap_err():
        if isinstance(error, InvalidVariableText):
            error = InvalidWorkflowInputValue(
                variable_name=name, variable_type=error.variable_type, expected=error.expected
            )
        errors.append(error)
    return Err(errors)


def get_workflow_meta(section: ArtifactSection) -> Result[WorkflowMeta]:
    """Return workflow metadata only for the artifact's primary section."""
    if not section.primary or not isinstance(section.meta, WorkflowMeta):
        return Err([WorkflowSectionNotWorkflow(artifact_id=section.artifact_id, section_id=section.id)])
    return Ok(section.meta)


@unwrap_to_error
def prepare_workflow_start(
    workflow: Artifact, inputs: Mapping[VariableName, str | VariableValue[object]]
) -> Result[ChangeStartWorkflow]:
    """Validate the workflow and its inputs and build a change without accessing session state.

    Use caches.get().artifacts.load_for_view(artifact_id) to load the workflow in the same
    render mode the machine uses to resolve its primary section when applying the change.
    Raw text is parsed by the declared type. Bound values must already have that type.
    Callers that already meet these preconditions can construct ChangeStartWorkflow directly.
    """
    workflow.validate_artifact().unwrap()
    primary = workflow.primary_section().unwrap()
    meta = get_workflow_meta(primary).unwrap()

    errors: EnvironmentErrors = [
        UnexpectedWorkflowInput(variable_name=name) for name in inputs if name not in meta.inputs
    ]
    errors.extend(
        MissingWorkflowInput(variable_name=name, variable_type=meta.vars[name].type.name)
        for name in meta.inputs
        if name not in inputs and meta.vars[name].default is None
    )
    if errors:
        return Err(errors)

    typed_inputs: VariableValues = {}
    for name, value in inputs.items():
        variable_type = meta.vars[name].type
        if isinstance(value, str):
            value = _parse_workflow_input(name, variable_type, value).unwrap()
        elif value.type != variable_type:
            mismatch = WorkflowInputTypeMismatch(
                variable_name=name, variable_type=variable_type.name, actual_type=value.type.name
            )
            return Err([mismatch])
        typed_inputs[name] = value

    primary_section_id = artifact_section_id(workflow.id, primary.id)
    return Ok(ChangeStartWorkflow(primary_section_id=primary_section_id, inputs=typed_inputs))


def _validate_input_values(
    source: ArtifactSection,
    destination: OperationMeta,
    transition: NamedTransition,
    sources: Mapping[VariableName, VariableValue[object]],
    assigned: Set[VariableName],
) -> Result[None]:
    field, route = transition
    for name in destination.inputs:
        variable = route.inputs_from.get(name)
        if variable is None:
            if name in assigned:
                continue
            variable = name
        elif variable in sources:
            continue

        missing = UnassignedTransitionSource(
            artifact_id=source.artifact_id,
            section_id=source.id,
            field=field,
            destination_id=route.id,
            input_name=name,
            variable_name=variable,
        )
        return Err([missing])
    return Ok(None)


@unwrap_to_error
def prepare_transition(
    artifact: Artifact,
    task: Task,
    unit: WorkUnit,
    transition: NamedTransition,
    *,
    extra_sources: Mapping[VariableName, VariableValue[object]],
    workflow_updates: Mapping[VariableName, VariableValue[object]],
) -> Result[list[Change]]:
    """Return changes for a validated transition without mutating the task or current visit.

    unit.operation_id must identify the source section passed to validate_transition.
    At workflow entry this is the primary workflow section.

    The task already holds its startup values, including workflow defaults. The caller supplies
    the referenced extra sources with their declared types and validates the targets and types
    of workflow_updates. All bindings read the same pending updates.
    """
    _, route = transition
    parts = split_artifact_section_id(unit.operation_id)
    assert parts is not None
    source = artifact.get_section(parts.section_id).unwrap()
    assert isinstance(source.meta, VariableScopeMeta)
    destination = artifact.get_section(route.id).unwrap().meta
    assert isinstance(destination, OperationMeta)

    # Read every binding from the same snapshot, including pending workflow assignments.
    sources = task.variables | source.meta.local_values(unit.variables)
    sources.update(extra_sources)
    sources.update(workflow_updates)

    local_values = variable_defaults(destination.vars)
    updates = dict(workflow_updates)
    assigned = local_values.keys() | task.variables.keys() | updates.keys()
    _validate_input_values(source, destination, transition, sources, assigned).unwrap()

    for name, variable in route.inputs_from.items():
        target = local_values if name in destination.vars else updates
        target[name] = sources[variable]

    changes: list[Change] = [
        ChangeSetTaskVariable(task_id=task.id, name=name, value=value) for name, value in updates.items()
    ]
    operation_id = artifact_section_id(artifact.id, route.id)
    changes.append(ChangeAddWorkUnit(task_id=task.id, operation_id=operation_id, variables=local_values))
    return Ok(changes)

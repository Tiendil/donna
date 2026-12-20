import enum
from collections.abc import Iterator, Mapping, Sequence, Set

import pydantic
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import EnvironmentErrors, FieldValidationError
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error

from donna.domain.artifact_ids import (
    ArtifactId,
    ArtifactSectionId,
    ArtifactSectionParts,
    artifact_section_id,
    split_artifact_section_id,
)
from donna.domain.entities import VariableDeclaration, VariableType, VariableTypeName, VariableValue
from donna.domain.errors import InvalidVariableText
from donna.domain.ids import SectionId, VariableName
from donna.domain.internal_ids import TaskId
from donna.machine.artifacts import (
    Artifact,
    ArtifactSection,
    ArtifactSectionConfig,
    ArtifactSectionMeta,
    InputContractConfig,
    VariableConfig,
)
from donna.machine.caches import caches
from donna.machine.changes import (
    Change,
    ChangeAddWorkUnit,
    ChangeSetTaskVariable,
    ChangeSetWorkUnitVariable,
    ChangeStartWorkflow,
)
from donna.machine.errors import (
    InvalidOperationInputValue,
    InvalidOperationTransition,
    InvalidTransitionBinding,
    InvalidTransitionDestination,
    InvalidWorkflowInputValue,
    LocalVariableShadowsWorkflowVariable,
    MissingOperationInput,
    MissingWorkflowInput,
    MissingWorkflowOutput,
    NoActionDestinations,
    NoPendingRetry,
    UnassignedTransitionSource,
    UndeclaredOperationInput,
    UndeclaredRetryVariable,
    UnexpectedOperationInput,
    UnexpectedWorkflowInput,
    WorkflowInputTypeMismatch,
    WorkflowOutputTypeMismatch,
    WorkflowSectionNotWorkflow,
)
from donna.machine.primitives import Primitive
from donna.machine.tasks import Task, VariableValues, WorkUnit

type VariableDeclarations = Mapping[VariableName, VariableDeclaration[object]]
type NamedVariableDeclaration = tuple[VariableName, VariableDeclaration[object]]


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

    def output_declarations(self) -> Iterator[NamedVariableDeclaration]:
        """Yield output names and their declarations in contract order.

        Each name in outputs must be unique and declared in vars.
        """
        for name in self.outputs:
            yield name, self.vars[name]

    def collect_outputs(
        self, workflow_id: ArtifactSectionId, variables: Mapping[VariableName, VariableValue[object]]
    ) -> Result[VariableValues]:
        """Collect outputs in contract order from the task's current variables.

        Report all missing or mistyped outputs against the workflow's primary section ID.
        """
        outputs: VariableValues = {}
        errors: EnvironmentErrors = []
        for name, declaration in self.output_declarations():
            expected = declaration.type
            value = variables.get(name)
            if value is None:
                errors.append(
                    MissingWorkflowOutput(workflow_id=workflow_id, variable_name=name, variable_type=expected.name)
                )
            elif value.type != expected:
                errors.append(
                    WorkflowOutputTypeMismatch(
                        workflow_id=workflow_id,
                        variable_name=name,
                        variable_type=expected.name,
                        actual_type=value.type.name,
                    )
                )
            else:
                outputs[name] = value
        if errors:
            return Err(errors)
        return Ok(outputs)


class OperationConfig(ArtifactSectionConfig):
    fsm_mode: FsmMode = FsmMode.normal
    vars: dict[VariableName, VariableConfig] = pydantic.Field(default_factory=dict)
    contract: InputContractConfig = pydantic.Field(default_factory=InputContractConfig)


class OperationMeta(VariableScopeMeta):
    """Pass vars=config.vars and inputs=config.contract.inputs when building metadata for workflow validation."""

    fsm_mode: FsmMode = FsmMode.normal
    allowed_transitions: list[SectionId]

    @unwrap_to_error
    def validate_variables(
        self, artifact_id: ArtifactId, section_id: SectionId, workflow_vars: VariableDeclarations
    ) -> Result[None]:
        """Check that local names are distinct from workflow names and every input is declared."""
        self._validate_no_variable_shadowing(artifact_id, section_id, workflow_vars).unwrap()
        self._validate_input_declarations(artifact_id, section_id, workflow_vars).unwrap()
        return Ok(None)

    def _validate_no_variable_shadowing(
        self, artifact_id: ArtifactId, section_id: SectionId, workflow_vars: VariableDeclarations
    ) -> Result[None]:
        for name in self.vars:
            if name in workflow_vars:
                conflict = LocalVariableShadowsWorkflowVariable(
                    artifact_id=artifact_id, section_id=section_id, variable_name=name
                )
                return Err([conflict])
        return Ok(None)

    def _validate_input_declarations(
        self, artifact_id: ArtifactId, section_id: SectionId, workflow_vars: VariableDeclarations
    ) -> Result[None]:
        for name in self.inputs:
            if name not in self.vars and name not in workflow_vars:
                missing = UndeclaredOperationInput(artifact_id=artifact_id, section_id=section_id, variable_name=name)
                return Err([missing])
        return Ok(None)

    def local_values(self, visit_values: VariableValues) -> VariableValues:
        return variable_defaults(self.vars) | visit_values

    def requires_assignment(self, name: VariableName, assigned_workflow_vars: Set[VariableName]) -> bool:
        """A new visit starts with fresh local defaults and the workflow's current values."""
        if name in self.vars:
            return self.vars[name].default is None
        return name not in assigned_workflow_vars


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


def _parse_input(
    name: VariableName,
    variable_type: VariableType[object],
    text: str,
    *,
    operation_id: ArtifactSectionId | None = None,
) -> Result[VariableValue[object]]:
    parsed = variable_type.parse_text(text)
    if parsed.is_ok():
        return Ok(VariableValue(type=variable_type, value=parsed.unwrap()))

    errors: EnvironmentErrors = []
    for error in parsed.unwrap_err():
        if not isinstance(error, InvalidVariableText):
            errors.append(error)
        elif operation_id is None:
            errors.append(
                InvalidWorkflowInputValue(
                    variable_name=name, variable_type=error.variable_type, expected=error.expected
                )
            )
        else:
            errors.append(
                InvalidOperationInputValue(
                    operation_id=operation_id,
                    variable_name=name,
                    variable_type=error.variable_type,
                    expected=error.expected,
                )
            )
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
            value = _parse_input(name, variable_type, value).unwrap()
        elif value.type != variable_type:
            mismatch = WorkflowInputTypeMismatch(
                variable_name=name, variable_type=variable_type.name, actual_type=value.type.name
            )
            return Err([mismatch])
        typed_inputs[name] = value

    primary_section_id = artifact_section_id(workflow.id, primary.id)
    return Ok(ChangeStartWorkflow(primary_section_id=primary_section_id, inputs=typed_inputs))


def _operation_entry_changes(
    task_id: TaskId, operation_id: ArtifactSectionId, destination: OperationMeta, assignments: VariableValues
) -> list[Change]:
    """Apply validated assignments to their owners and initialize every local default for the new visit."""
    local_values = variable_defaults(destination.vars)
    changes: list[Change] = []
    for name, value in assignments.items():
        if name in destination.vars:
            local_values[name] = value
        else:
            changes.append(ChangeSetTaskVariable(task_id=task_id, name=name, value=value))

    changes.append(ChangeAddWorkUnit(task_id=task_id, operation_id=operation_id, variables=local_values))
    return changes


@unwrap_to_error
def _resolve_action_destination(
    artifact: Artifact, source: ArtifactSectionParts, target: ArtifactSectionParts
) -> Result[OperationMeta]:
    operation = artifact.get_section(source.section_id).unwrap().meta
    if (
        target.artifact_id != source.artifact_id
        or not isinstance(operation, OperationMeta)
        or target.section_id not in operation.allowed_transitions
    ):
        return Err([InvalidOperationTransition(operation_id=source.full_id, next_operation_id=target.full_id)])

    return _action_destination_meta(artifact, source.section_id, target.section_id)


@unwrap_to_error
def _action_destination_meta(artifact: Artifact, source: SectionId, target: SectionId) -> Result[OperationMeta]:
    destination = artifact.get_section(target).unwrap().meta
    if not isinstance(destination, OperationMeta):
        error = InvalidTransitionDestination(
            artifact_id=artifact.id, section_id=source, field="goto", destination_id=target
        )
        return Err([error])
    return Ok(destination)


type ActionDestinations = dict[ArtifactSectionId, OperationMeta]


@unwrap_to_error
def resolve_action_destinations(
    operation_id: ArtifactSectionId,
) -> Result[tuple[VariableDeclarations, ActionDestinations]]:
    """Return workflow declarations and validated destinations in order of first goto.

    Load the issuing operation's workflow in view mode through the bound artifact cache.
    """
    source = split_artifact_section_id(operation_id)
    assert source is not None
    artifact = caches.get().artifacts.load_for_view(source.artifact_id).unwrap()
    operation = artifact.get_section(source.section_id).unwrap().meta
    if not isinstance(operation, OperationMeta) or not operation.allowed_transitions:
        return Err([NoActionDestinations(artifact_id=artifact.id, section_id=source.section_id)])

    workflow_vars = _workflow_variables(artifact).unwrap()
    destinations: ActionDestinations = {}
    for section_id in operation.allowed_transitions:
        destination = _action_destination_meta(artifact, source.section_id, section_id).unwrap()
        destination.validate_variables(artifact.id, section_id, workflow_vars).unwrap()
        destinations[artifact_section_id(artifact.id, section_id)] = destination
    return Ok((workflow_vars, destinations))


@unwrap_to_error
def _parse_operation_inputs(
    target: ArtifactSectionParts,
    destination: OperationMeta,
    inputs: Mapping[VariableName, str],
    *,
    workflow_vars: VariableDeclarations,
    assigned_workflow_vars: Set[VariableName],
) -> Result[VariableValues]:
    destination.validate_variables(target.artifact_id, target.section_id, workflow_vars).unwrap()
    declarations = {**workflow_vars, **destination.vars}
    errors: EnvironmentErrors = [
        UnexpectedOperationInput(operation_id=target.full_id, variable_name=name)
        for name in inputs
        if name not in destination.inputs
    ]
    errors.extend(
        MissingOperationInput(
            operation_id=target.full_id, variable_name=name, variable_type=declarations[name].type.name
        )
        for name in destination.inputs
        if name not in inputs and destination.requires_assignment(name, assigned_workflow_vars)
    )
    if errors:
        return Err(errors)

    assignments = {
        name: _parse_input(name, declarations[name].type, text, operation_id=target.full_id).unwrap()
        for name, text in inputs.items()
    }
    return Ok(assignments)


@unwrap_to_error
def prepare_action_transition(
    task: Task,
    operation_id: ArtifactSectionId,
    next_operation_id: ArtifactSectionId,
    inputs: Mapping[VariableName, str],
) -> Result[list[Change]]:
    """Prepare a pending request's selected transition using its issuing task and the workflow in view mode."""
    source = split_artifact_section_id(operation_id)
    target = split_artifact_section_id(next_operation_id)
    assert source is not None and target is not None
    artifact = caches.get().artifacts.load_for_view(source.artifact_id).unwrap()
    destination = _resolve_action_destination(artifact, source, target).unwrap()
    assignments = _parse_operation_inputs(
        target,
        destination,
        inputs,
        workflow_vars=_workflow_variables(artifact).unwrap(),
        assigned_workflow_vars=task.variables.keys(),
    ).unwrap()
    return Ok(_operation_entry_changes(task.id, next_operation_id, destination, assignments))


@unwrap_to_error
def prepare_retry_assignments(unit: WorkUnit | None, assignments: Mapping[VariableName, str]) -> Result[list[Change]]:
    """Check optional replacements for the active failed visit against its declarations.

    Pass the saved state's get_next_work_unit() and bind the artifact cache.
    Apply the returned changes together and save them before retrying the same visit.
    """
    if unit is None or not unit.awaiting_retry:
        return Err([NoPendingRetry()])

    parts = split_artifact_section_id(unit.operation_id)
    assert parts is not None
    artifact = caches.get().artifacts.load_for_view(parts.artifact_id).unwrap()
    workflow_vars = _workflow_variables(artifact).unwrap()
    operation = artifact.get_section(parts.section_id).unwrap().meta
    local_vars: VariableDeclarations = {}
    if isinstance(operation, OperationMeta):
        operation.validate_variables(artifact.id, parts.section_id, workflow_vars).unwrap()
        local_vars = operation.vars

    declarations = {**workflow_vars, **local_vars}
    errors: EnvironmentErrors = [
        UndeclaredRetryVariable(operation_id=unit.operation_id, variable_name=name)
        for name in assignments
        if name not in declarations
    ]
    if errors:
        return Err(errors)

    changes: list[Change] = []
    for name, text in assignments.items():
        value = _parse_input(name, declarations[name].type, text, operation_id=unit.operation_id).unwrap()
        changes.append(
            ChangeSetWorkUnitVariable(work_unit_id=unit.id, name=name, value=value)
            if name in local_vars
            else ChangeSetTaskVariable(task_id=unit.task_id, name=name, value=value)
        )
    return Ok(changes)


def _validate_input_values(
    source: ArtifactSection,
    destination: OperationMeta,
    transition: NamedTransition,
    sources: Mapping[VariableName, VariableValue[object]],
    assigned_workflow_vars: Set[VariableName],
) -> Result[None]:
    field, route = transition
    for name in destination.inputs:
        variable = route.inputs_from.get(name)
        if variable is None:
            if not destination.requires_assignment(name, assigned_workflow_vars):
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

    assigned = task.variables.keys() | workflow_updates.keys()
    _validate_input_values(source, destination, transition, sources, assigned).unwrap()

    assignments = dict(workflow_updates)
    assignments.update({name: sources[variable] for name, variable in route.inputs_from.items()})
    operation_id = artifact_section_id(artifact.id, route.id)
    return Ok(_operation_entry_changes(task.id, operation_id, destination, assignments))

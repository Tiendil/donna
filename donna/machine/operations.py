import enum
from collections import deque
from collections.abc import Iterator, Mapping, Sequence, Set
from typing import ClassVar, Self

import pydantic
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import EnvironmentErrors, error_scope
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
    AutomaticTransition,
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
    RunWorkflowInvalidInput,
    RunWorkflowInvalidOutput,
    RunWorkflowMissingInput,
    UnassignedTaskVariable,
    UnassignedTransitionSource,
    UndeclaredOperationInput,
    UndeclaredRetryVariable,
    UndeclaredTaskVariable,
    UnexpectedOperationInput,
    UnexpectedWorkflowInput,
    WorkflowInputTypeMismatch,
    WorkflowOutputTypeMismatch,
    WorkflowSectionNotWorkflow,
)
from donna.machine.primitives import Primitive
from donna.machine.tasks import OperationVisit, ReturnToCaller, ReturnToCli, Task, VariableValues, WorkUnit

type VariableDeclarations = Mapping[VariableName, VariableDeclaration[object]]
type NamedVariableDeclaration = tuple[VariableName, VariableDeclaration[object]]


class FsmMode(enum.StrEnum):
    start = "start"
    normal = "normal"
    final = "final"


class OperationKind(Primitive):
    pass


class Transition(BaseEntity):
    """One route declared by the owning section.

    The field identifies the route in diagnostics. An external caller supplies inputs
    when inputs_from is None. Automatic routes map destination inputs to source names.
    Use an empty mapping for automatic entry without explicit bindings.
    """

    destination_id: SectionId
    field: str
    inputs_from: dict[VariableName, VariableName] | None

    @classmethod
    def automatic(cls, field: str, route: AutomaticTransition) -> Self:
        return cls(destination_id=route.id, field=field, inputs_from=route.inputs_from)


class VariableScopeMeta(ArtifactSectionMeta):
    """Variables declared by a section and inputs it accepts on entry."""

    extra_sources: ClassVar[Mapping[VariableName, VariableTypeName]] = {}
    vars: VariableDeclarations = pydantic.Field(default_factory=dict)
    inputs: list[VariableName] = pydantic.Field(default_factory=list)

    def provides_value(self, name: VariableName) -> bool:
        """Check a declaration at transition time. By default only inputs and defaults provide values."""
        return self.vars[name].default is not None or name in self.inputs

    def bindings_to_check(
        self, destination_inputs: Sequence[VariableName], inputs_from: dict[VariableName, VariableName]
    ) -> Mapping[VariableName, VariableName]:
        """Return the input-to-source mapping for validation. Only explicit bindings assign values."""
        return inputs_from

    def local_values(self, visit_values: VariableValues) -> VariableValues:
        """Return local sources for this transition. Workflow values live on the task."""
        return {}


class WorkflowMeta(VariableScopeMeta):
    """Declarations can have different value types. Only format values parsed by the corresponding type."""

    start_operation_id: AutomaticTransition | None = None
    outputs: list[VariableName] = pydantic.Field(default_factory=list)

    def bindings_to_check(
        self, destination_inputs: Sequence[VariableName], inputs_from: dict[VariableName, VariableName]
    ) -> Mapping[VariableName, VariableName]:
        # At entry, unbound workflow inputs must already have startup values.
        implicit = {name: name for name in destination_inputs if name in self.vars}
        return implicit | inputs_from

    def output_declarations(self) -> Iterator[NamedVariableDeclaration]:
        """Yield output names and their declarations in contract order.

        Each name in outputs must be unique and declared in vars.
        """
        for name in self.outputs:
            yield name, self.vars[name]

    def required_inputs(self) -> Iterator[NamedVariableDeclaration]:
        """Yield startup inputs that have no default, in contract order."""
        for name in self.inputs:
            declaration = self.vars[name]
            if declaration.default is None:
                yield name, declaration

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
    """Pass vars=config.vars and inputs=config.contract.inputs when building metadata for workflow validation.

    Include each route in allowed_transitions, even when several share a destination.
    Declare any additional binding sources and their types in extra_sources.
    Their names must be distinct from workflow and operation variables.
    List each task_variable name once, in order of first use in the body followed by the executable script.
    Omit referenced_variables for operations without such references.
    """

    fsm_mode: FsmMode = FsmMode.normal
    allowed_transitions: list[Transition]
    referenced_variables: list[VariableName] = pydantic.Field(default_factory=list)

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

    def validate_body_references(
        self, artifact_id: ArtifactId, section_id: SectionId, workflow_vars: VariableDeclarations
    ) -> Result[None]:
        """Check task_variable names during workflow validation without requiring assigned values."""
        for name in self.referenced_variables:
            if name not in self.vars and name not in workflow_vars:
                missing = UndeclaredTaskVariable(artifact_id=artifact_id, section_id=section_id, variable_name=name)
                return Err([missing])
        return Ok(None)

    def validate_visit(self, task: Task, visit: OperationVisit) -> Result[None]:
        """Require values only for direct references in the current operation."""
        for name in self.referenced_variables:
            if name not in visit.variables and name not in task.variables:
                return Err([UnassignedTaskVariable(operation_id=visit.operation_id, variable_name=name)])
        return Ok(None)

    def local_values(self, visit_values: VariableValues) -> VariableValues:
        return variable_defaults(self.vars) | visit_values

    def requires_assignment(self, name: VariableName, assigned_workflow_vars: Set[VariableName]) -> bool:
        """A new visit starts with fresh local defaults and the workflow's current values."""
        if name in self.vars:
            return self.vars[name].default is None
        return name not in assigned_workflow_vars


class WorkflowCallMeta(OperationMeta):
    """Map child inputs and outputs to caller variables. A single automatic route follows the child return."""

    workflow_id: ArtifactId
    inputs_from: dict[VariableName, VariableName]
    outputs_to: dict[VariableName, VariableName]

    @pydantic.field_validator("allowed_transitions")
    @classmethod
    def validate_continuation(cls, transitions: list[Transition]) -> list[Transition]:
        if len(transitions) != 1 or transitions[0].inputs_from is None:
            raise ValueError("A workflow call requires exactly one automatic transition.")
        return transitions

    def can_supply_child_input(self, name: VariableName) -> bool:
        """Check a visible source before the call. Earlier operations may have assigned workflow variables.

        A local source needs an input or default because child outputs arrive only on return.
        """
        return name not in self.vars or super().provides_value(name)

    def provides_value(self, name: VariableName) -> bool:
        return name in self.outputs_to.values() or super().provides_value(name)


@unwrap_to_error
def _workflow_variables(artifact: Artifact) -> Result[VariableDeclarations]:
    primary = artifact.primary_section().unwrap().meta
    return Ok(primary.vars if isinstance(primary, WorkflowMeta) else {})


def _transition_destination(artifact: Artifact, source: SectionId, transition: Transition) -> Result[OperationMeta]:
    target = artifact.get_section(transition.destination_id)
    destination = None if target.is_err() else target.unwrap().meta
    if isinstance(destination, OperationMeta):
        return Ok(destination)
    error = InvalidTransitionDestination(
        artifact_id=artifact.id, section_id=source, field=transition.field, destination_id=transition.destination_id
    )
    return Err([error])


def validate_operation_transitions(artifact: Artifact, section: ArtifactSection) -> Result[None]:
    """Check every route of an operation before execution, including all outcomes of a script."""
    assert isinstance(section.meta, OperationMeta)
    errors: EnvironmentErrors = []
    for transition in section.meta.allowed_transitions:
        errors.extend(validate_transition(artifact, section, transition).err() or [])
    if errors:
        return Err(errors)
    return Ok(None)


@unwrap_to_error
def validate_transition(artifact: Artifact, source: ArtifactSection, transition: Transition) -> Result[None]:
    """Check the destination of any route and the bindings of an automatic route."""
    destination = _transition_destination(artifact, source.id, transition).unwrap()
    if transition.inputs_from is None:
        return Ok(None)

    assert isinstance(source.meta, VariableScopeMeta)
    workflow_vars = _workflow_variables(artifact).unwrap()

    problems = {
        name: "This local input has no default or binding."
        for name in destination.inputs
        if name in destination.vars and destination.vars[name].default is None and name not in transition.inputs_from
    }
    for name, variable in source.meta.bindings_to_check(destination.inputs, transition.inputs_from).items():
        reason = _binding_problem(source.meta, destination, workflow_vars, name, variable)
        if reason is not None:
            problems[name] = reason

    if not problems:
        return Ok(None)

    errors: EnvironmentErrors = [
        InvalidTransitionBinding(
            artifact_id=artifact.id,
            section_id=source.id,
            field=transition.field,
            destination_id=transition.destination_id,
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
    name: VariableName,
    variable: VariableName,
) -> str | None:
    if name not in destination.inputs:
        return "The destination must list this input in `contract.inputs`."
    target = destination.vars.get(name, workflow_vars.get(name))
    if target is None:
        return "The destination operation or workflow must declare this input."
    return _binding_source_problem(source, workflow_vars, variable, target.type.name)


def _binding_source_problem(
    source: VariableScopeMeta, workflow_vars: VariableDeclarations, variable: VariableName, expected: VariableTypeName
) -> str | None:
    declared_here = source.vars.get(variable)
    declaration = workflow_vars.get(variable, declared_here)
    if declaration is not None and variable in source.extra_sources:
        return f"Source `{variable}` names both a declared variable and an extra source."
    source_type = declaration.type.name if declaration is not None else source.extra_sources.get(variable)
    if source_type is None:
        return f"Source `{variable}` is not visible in the source section."
    if source_type != expected:
        return f"Source `{variable}` has type `{source_type}` but this input has type `{expected}`."
    if declared_here is not None and not source.provides_value(variable):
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


def _workflow_input_errors(
    section: ArtifactSection, workflow_vars: VariableDeclarations, child: WorkflowMeta
) -> Iterator[RunWorkflowInvalidInput]:
    call = section.meta
    assert isinstance(call, WorkflowCallMeta)
    for input_name, name in call.inputs_from.items():
        source = call.vars.get(name, workflow_vars.get(name))
        if input_name not in child.inputs:
            reason = "The child does not list this input in `contract.inputs`."
        elif source is None:
            reason = "The calling operation and its workflow do not declare this variable."
        elif source.type != child.vars[input_name].type:
            reason = (
                f"The source has type `{source.type.name}` but the child input has type "
                f"`{child.vars[input_name].type.name}`."
            )
        elif not call.can_supply_child_input(name):
            reason = "This local variable has no value before the child starts."
        else:
            continue
        yield RunWorkflowInvalidInput(
            artifact_id=section.artifact_id,
            section_id=section.id,
            workflow_id=call.workflow_id,
            input_name=input_name,
            variable_name=name,
            reason=reason,
        )


def _workflow_output_errors(
    section: ArtifactSection,
    workflow_vars: VariableDeclarations,
    output_types: Mapping[VariableName, VariableTypeName],
) -> Iterator[RunWorkflowInvalidOutput]:
    call = section.meta
    assert isinstance(call, WorkflowCallMeta)
    seen: set[VariableName] = set()
    for output, name in call.outputs_to.items():
        target = call.vars.get(name, workflow_vars.get(name))
        if output not in output_types:
            reason = "The child must list this output in `contract.outputs`."
        elif target is None:
            reason = "The calling operation or its workflow must declare this variable."
        elif name in seen:
            reason = "Another child output already targets this variable."
        elif output_types[output] != target.type.name:
            reason = (
                f"The child output has type `{output_types[output]}` but the target has type `{target.type.name}`."
            )
        else:
            seen.add(name)
            continue
        yield RunWorkflowInvalidOutput(
            artifact_id=section.artifact_id,
            section_id=section.id,
            workflow_id=call.workflow_id,
            output_name=output,
            variable_name=name,
            reason=reason,
        )


@unwrap_to_error
def validate_workflow_call(caller: Artifact, section: ArtifactSection, child: Artifact) -> Result[None]:
    """Check required inputs and both directions of a WorkflowCallMeta section's bindings."""
    call = section.meta
    assert isinstance(call, WorkflowCallMeta)
    meta = get_workflow_meta(child.primary_section().unwrap()).unwrap()
    workflow_vars = _workflow_variables(caller).unwrap()
    errors: EnvironmentErrors = [
        RunWorkflowMissingInput(
            artifact_id=section.artifact_id,
            section_id=section.id,
            workflow_id=child.id,
            variable_name=name,
            variable_type=declaration.type.name,
        )
        for name, declaration in meta.required_inputs()
        if name not in call.inputs_from
    ]
    errors.extend(_workflow_input_errors(section, workflow_vars, meta))
    output_types = {name: declaration.type.name for name, declaration in meta.output_declarations()}
    errors.extend(_workflow_output_errors(section, workflow_vars, output_types))
    if errors:
        return Err(errors)
    return Ok(None)


def _queue_workflow_calls(artifact: Artifact, pending: deque[Artifact]) -> Result[None]:
    """Check each call and queue every loadable child, even if the call has invalid inputs."""
    errors: EnvironmentErrors = []
    for section in artifact.sections:
        if not isinstance(section.meta, WorkflowCallMeta):
            continue
        with error_scope(artifact_section_id(artifact.id, section.id), environment=True):
            loaded = caches.get().artifacts.load_for_view(section.meta.workflow_id)
        if loaded.is_err():
            errors.extend(loaded.unwrap_err())
            continue
        child = loaded.unwrap()
        pending.append(child)
        errors.extend(validate_workflow_call(artifact, section, child).err() or [])
    if errors:
        return Err(errors)
    return Ok(None)


def validate_artifacts(artifacts: Sequence[Artifact]) -> Result[None]:
    """Validate each artifact once and check every workflow call, including calls back to an ancestor.

    Pass artifacts loaded in view mode. Bind the machine caches and the project and workspace
    configuration so Donna can resolve the called workflows in the same workspace.
    """
    pending = deque(artifacts)
    visited: set[ArtifactId] = set()
    errors: EnvironmentErrors = []
    while pending:
        artifact = pending.popleft()
        if artifact.id in visited:
            continue
        visited.add(artifact.id)

        errors.extend(artifact.validate_artifact().err() or [])
        errors.extend(_queue_workflow_calls(artifact, pending).err() or [])

    if errors:
        return Err(errors)
    return Ok(None)


@unwrap_to_error
def prepare_workflow_start(
    workflow: Artifact, inputs: Mapping[VariableName, str | VariableValue[object]]
) -> Result[ChangeStartWorkflow]:
    """Validate the workflow and its inputs and build a start change that returns results to the CLI.

    This function does not access session state.
    Use caches.get().artifacts.load_for_view(artifact_id) to load the workflow in the same
    render mode the machine uses to resolve its primary section when applying the change.
    Raw text is parsed by the declared type. Bound values must already have that type.
    Callers that already meet these preconditions can construct ChangeStartWorkflow directly.
    """
    validate_artifacts([workflow]).unwrap()
    primary = workflow.primary_section().unwrap()
    meta = get_workflow_meta(primary).unwrap()

    errors: EnvironmentErrors = [
        UnexpectedWorkflowInput(variable_name=name) for name in inputs if name not in meta.inputs
    ]
    errors.extend(
        MissingWorkflowInput(variable_name=name, variable_type=declaration.type.name)
        for name, declaration in meta.required_inputs()
        if name not in inputs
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
    return Ok(ChangeStartWorkflow(primary_section_id=primary_section_id, inputs=typed_inputs, return_to=ReturnToCli()))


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

    visit = OperationVisit(task_id=task_id, operation_id=operation_id, variables=local_values)
    changes.append(ChangeAddWorkUnit(visit=visit))
    return changes


def _action_transitions(section: ArtifactSection) -> dict[SectionId, Transition]:
    """Keep the first externally selectable route to each destination in declaration order."""
    transitions: dict[SectionId, Transition] = {}
    if isinstance(section.meta, OperationMeta):
        for transition in section.meta.allowed_transitions:
            if transition.inputs_from is None:
                transitions.setdefault(transition.destination_id, transition)
    return transitions


@unwrap_to_error
def _resolve_action_destination(
    artifact: Artifact, source: ArtifactSectionParts, target: ArtifactSectionParts
) -> Result[OperationMeta]:
    section = artifact.get_section(source.section_id).unwrap()
    transition = _action_transitions(section).get(target.section_id)
    if target.artifact_id != source.artifact_id or transition is None:
        return Err([InvalidOperationTransition(operation_id=source.full_id, next_operation_id=target.full_id)])
    return _transition_destination(artifact, source.section_id, transition)


type ActionDestinations = dict[ArtifactSectionId, OperationMeta]


@unwrap_to_error
def resolve_action_destinations(
    operation_id: ArtifactSectionId,
) -> Result[tuple[VariableDeclarations, ActionDestinations]]:
    """Return workflow declarations and externally selectable destinations in declaration order.

    Load the issuing operation's workflow in view mode through the bound artifact cache.
    """
    source = split_artifact_section_id(operation_id)
    assert source is not None
    artifact = caches.get().artifacts.load_for_view(source.artifact_id).unwrap()
    transitions = _action_transitions(artifact.get_section(source.section_id).unwrap())
    if not transitions:
        return Err([NoActionDestinations(artifact_id=artifact.id, section_id=source.section_id)])

    workflow_vars = _workflow_variables(artifact).unwrap()
    destinations: ActionDestinations = {}
    for section_id, transition in transitions.items():
        destination = _transition_destination(artifact, source.section_id, transition).unwrap()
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

    visit = unit.visit
    parts = split_artifact_section_id(visit.operation_id)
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
        UndeclaredRetryVariable(operation_id=visit.operation_id, variable_name=name)
        for name in assignments
        if name not in declarations
    ]
    if errors:
        return Err(errors)

    changes: list[Change] = []
    for name, text in assignments.items():
        value = _parse_input(name, declarations[name].type, text, operation_id=visit.operation_id).unwrap()
        changes.append(
            ChangeSetWorkUnitVariable(work_unit_id=unit.id, name=name, value=value)
            if name in local_vars
            else ChangeSetTaskVariable(task_id=visit.task_id, name=name, value=value)
        )
    return Ok(changes)


def _validate_input_values(
    source: ArtifactSection,
    destination: OperationMeta,
    transition: Transition,
    sources: Set[VariableName],
    assigned_workflow_vars: Set[VariableName],
) -> Result[None]:
    assert transition.inputs_from is not None
    for name in destination.inputs:
        variable = transition.inputs_from.get(name)
        if variable is None:
            if not destination.requires_assignment(name, assigned_workflow_vars):
                continue
            variable = name
        elif variable in sources:
            continue

        missing = UnassignedTransitionSource(
            artifact_id=source.artifact_id,
            section_id=source.id,
            field=transition.field,
            destination_id=transition.destination_id,
            input_name=name,
            variable_name=variable,
        )
        return Err([missing])
    return Ok(None)


@unwrap_to_error
def prepare_transition(
    artifact: Artifact,
    task: Task,
    visit: OperationVisit,
    transition: Transition,
    *,
    extra_sources: Mapping[VariableName, VariableValue[object]],
    workflow_updates: Mapping[VariableName, VariableValue[object]],
) -> Result[list[Change]]:
    """Return changes for a validated automatic transition without mutating the task or current visit.

    visit.operation_id must identify the source section passed to validate_transition.
    At workflow entry this is the primary workflow section.

    The task already holds its startup values, including workflow defaults. The caller supplies
    the referenced extra sources with their declared types and validates the targets and types
    of workflow_updates. All bindings read the same pending updates.
    """
    assert transition.inputs_from is not None
    parts = split_artifact_section_id(visit.operation_id)
    assert parts is not None
    source = artifact.get_section(parts.section_id).unwrap()
    assert isinstance(source.meta, VariableScopeMeta)
    destination = artifact.get_section(transition.destination_id).unwrap().meta
    assert isinstance(destination, OperationMeta)

    # Read every binding from the same snapshot, including pending workflow assignments.
    sources = task.variables | source.meta.local_values(visit.variables)
    sources.update(extra_sources)
    sources.update(workflow_updates)

    assigned = task.variables.keys() | workflow_updates.keys()
    _validate_input_values(source, destination, transition, sources.keys(), assigned).unwrap()

    assignments = dict(workflow_updates)
    assignments.update({name: sources[variable] for name, variable in transition.inputs_from.items()})
    operation_id = artifact_section_id(artifact.id, transition.destination_id)
    return Ok(_operation_entry_changes(task.id, operation_id, destination, assignments))


@unwrap_to_error
def prepare_return_to_caller(
    artifact: Artifact, section: ArtifactSection, task: Task, visit: OperationVisit
) -> Result[ReturnToCaller]:
    """Check the caller's next inputs before starting the child, counting its mapped outputs as available.

    Pass the current WorkflowCallMeta section after validate_transition. Check the child's
    contract with validate_workflow_call before applying the returned bindings.
    """
    call = section.meta
    assert isinstance(call, WorkflowCallMeta)
    [transition] = call.allowed_transitions
    assert transition.inputs_from is not None
    destination = artifact.get_section(transition.destination_id).unwrap().meta
    assert isinstance(destination, OperationMeta)

    targets = set(call.outputs_to.values())
    sources = task.variables.keys() | call.local_values(visit.variables).keys() | targets
    assigned = task.variables.keys() | (targets - call.vars.keys())
    _validate_input_values(section, destination, transition, sources, assigned).unwrap()
    route = AutomaticTransition(id=transition.destination_id, inputs_from=transition.inputs_from)
    return Ok(ReturnToCaller(caller=visit, outputs_to=call.outputs_to, next_operation_id=route))


@unwrap_to_error
def prepare_workflow_return(caller: Task, return_to: ReturnToCaller, outputs: VariableValues) -> Result[list[Change]]:
    """Apply validated results to the suspended visit's sources and prepare the next visit in one batch.

    Bind the artifact cache and supply all declared child outputs. Only workflow assignments
    survive the calling visit. A local result can reach the next visit through an explicit binding.
    """
    visit = return_to.caller
    parts = split_artifact_section_id(visit.operation_id)
    assert parts is not None
    artifact = caches.get().artifacts.load_for_view(parts.artifact_id).unwrap()
    section = artifact.get_section(parts.section_id).unwrap()
    assert isinstance(section.meta, WorkflowCallMeta)

    # Bindings belong to the saved visit. Check them against the values and declarations available at finish.
    [continuation] = section.meta.allowed_transitions
    transition = Transition.automatic(continuation.field, return_to.next_operation_id)
    call = section.meta.replace(outputs_to=return_to.outputs_to, allowed_transitions=[transition])
    source = section.replace(meta=call)
    output_types = {name: value.type.name for name, value in outputs.items()}
    errors: EnvironmentErrors = list(
        _workflow_output_errors(source, _workflow_variables(artifact).unwrap(), output_types)
    )
    if errors:
        return Err(errors)
    validate_transition(artifact, source, transition).unwrap()

    local_updates: VariableValues = {}
    workflow_updates: VariableValues = {}
    for output, target in call.outputs_to.items():
        updates = local_updates if target in call.vars else workflow_updates
        updates[target] = outputs[output]

    return prepare_transition(
        artifact,
        caller,
        visit,
        transition,
        extra_sources=local_updates,
        workflow_updates=workflow_updates,
    )

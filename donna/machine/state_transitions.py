"""Prepare state changes for workflow execution without mutating the session."""

from collections.abc import Mapping, Set

from llm_tool_cli.core.errors import EnvironmentErrors
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error

from donna.domain.artifact_ids import (
    ArtifactSectionId,
    ArtifactSectionParts,
    artifact_section_id,
    split_artifact_section_id,
)
from donna.domain.entities import VariableType, VariableValue
from donna.domain.errors import InvalidVariableText
from donna.domain.ids import VariableName
from donna.domain.internal_ids import TaskId
from donna.machine.artifacts import Artifact, ArtifactSection, AutomaticTransition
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
    InvalidWorkflowInputValue,
    MissingOperationInput,
    MissingWorkflowInput,
    NoPendingRetry,
    UnassignedTransitionSource,
    UndeclaredRetryVariable,
    UnexpectedOperationInput,
    UnexpectedWorkflowInput,
    WorkflowInputTypeMismatch,
)
from donna.machine.operations import (
    OperationMeta,
    Transition,
    VariableDeclarations,
    VariableScopeMeta,
    WorkflowCallMeta,
    _resolve_action_destination,
    _workflow_output_errors,
    _workflow_variables,
    get_workflow_meta,
    validate_artifacts,
    validate_transition,
    variable_defaults,
)
from donna.machine.tasks import OperationVisit, ReturnToCaller, ReturnToCli, Task, VariableValues, WorkUnit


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

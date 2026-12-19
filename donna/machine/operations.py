import enum
from collections.abc import Mapping, Set
from typing import cast

import pydantic
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import EnvironmentErrors, FieldValidationError
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error

from donna.domain.artifact_ids import artifact_section_id, split_artifact_section_id
from donna.domain.entities import VariableDeclaration, VariableTypeName, VariableValue
from donna.domain.ids import SectionId, VariableName
from donna.machine.artifacts import (
    Artifact,
    ArtifactSection,
    ArtifactSectionConfig,
    ArtifactSectionMeta,
    InputContractConfig,
    VariableConfig,
)
from donna.machine.changes import Change, ChangeAddWorkUnit, ChangeSetTaskVariable
from donna.machine.errors import InvalidTransitionBinding, InvalidTransitionDestination, UnassignedTransitionSource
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


class WorkflowMeta(ArtifactSectionMeta):
    """Declarations can have different value types. Only format values parsed by the corresponding type."""

    start_operation_id: SectionId | None = None
    vars: VariableDeclarations = pydantic.Field(default_factory=dict)
    inputs: list[VariableName] = pydantic.Field(default_factory=list)
    outputs: list[VariableName] = pydantic.Field(default_factory=list)


class OperationConfig(ArtifactSectionConfig):
    fsm_mode: FsmMode = FsmMode.normal
    vars: dict[VariableName, VariableConfig] = pydantic.Field(default_factory=dict)
    contract: InputContractConfig = pydantic.Field(default_factory=InputContractConfig)


class OperationMeta(ArtifactSectionMeta):
    """Pass vars=config.vars and inputs=config.contract.inputs when building metadata for workflow validation."""

    fsm_mode: FsmMode = FsmMode.normal
    allowed_transitions: set[SectionId]
    vars: VariableDeclarations = pydantic.Field(default_factory=dict)
    inputs: list[VariableName] = pydantic.Field(default_factory=list)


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
    """Check a source operation's route against the workflow and operation declarations.

    The caller pairs the routing field name with its transition and supplies the types of any
    extra sources. Their names must be distinct from workflow and source operation variables.
    """
    field, route = transition
    target = artifact.get_section(route.id)
    destination = None if target.is_err() else target.unwrap().meta
    if not isinstance(destination, OperationMeta):
        error = InvalidTransitionDestination(
            artifact_id=artifact.id, section_id=source.id, field=field, destination_id=route.id
        )
        return Err([error])

    operation = cast(OperationMeta, source.meta)
    workflow_vars = _workflow_variables(artifact).unwrap()

    problems = {
        name: "This local input needs a binding in `inputs_from` or a default."
        for name in destination.inputs
        if name in destination.vars and destination.vars[name].default is None and name not in route.inputs_from
    }
    for name, variable in route.inputs_from.items():
        reason = _binding_problem(operation, destination, workflow_vars, extra_sources, name, variable)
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
    operation: OperationMeta,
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
    local = operation.vars.get(variable)
    declaration = workflow_vars.get(variable, local)
    source_type = declaration.type.name if declaration is not None else extra_sources.get(variable)
    if source_type is None:
        return f"Source `{variable}` must be a visible variable or an output of the current operation."
    if source_type != target.type.name:
        return f"Source `{variable}` has type `{source_type}` but this input has type `{target.type.name}`."
    if local is not None and local.default is None and variable not in operation.inputs:
        return f"Give local source `{variable}` a default or list it in `contract.inputs` and supply it on entry."
    return None


def _defaults(declarations: VariableDeclarations) -> VariableValues:
    return {
        name: VariableValue(type=var.type, value=var.default)
        for name, var in declarations.items()
        if var.default is not None
    }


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

    The caller supplies the referenced extra sources with their declared types and validates
    the targets and types of workflow_updates. All bindings read the same pending updates.
    """
    _, route = transition
    parts = split_artifact_section_id(unit.operation_id)
    assert parts is not None
    source = artifact.get_section(parts.section_id).unwrap()
    operation = cast(OperationMeta, source.meta)
    destination = cast(OperationMeta, artifact.get_section(route.id).unwrap().meta)
    defaults = _defaults(_workflow_variables(artifact).unwrap())

    # Read every binding from the same snapshot, including pending workflow assignments.
    sources = defaults | _defaults(operation.vars) | task.variables | unit.variables
    sources.update(extra_sources)
    sources.update(workflow_updates)

    local_values = _defaults(destination.vars)
    updates = {name: defaults[name] for name in destination.inputs if name in defaults and name not in task.variables}
    updates.update(workflow_updates)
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

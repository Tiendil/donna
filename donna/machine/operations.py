"""Workflow and operation contracts, transition resolution and validation."""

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
from donna.domain.entities import VariableDeclaration, VariableTypeName, VariableValue
from donna.domain.ids import SectionId, VariableName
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
from donna.machine.errors import (
    InvalidOperationTransition,
    InvalidTransitionBinding,
    InvalidTransitionDestination,
    LocalVariableShadowsWorkflowVariable,
    MissingWorkflowOutput,
    NoActionDestinations,
    RunWorkflowInvalidInput,
    RunWorkflowInvalidOutput,
    RunWorkflowMissingInput,
    UnassignedTaskVariable,
    UndeclaredOperationInput,
    UndeclaredTaskVariable,
    WorkflowOutputTypeMismatch,
    WorkflowSectionNotWorkflow,
)
from donna.machine.primitives import Primitive
from donna.machine.tasks import OperationVisit, Task, VariableValues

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

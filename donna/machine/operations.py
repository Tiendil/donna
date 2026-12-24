"""Workflow and operation contracts, transition resolution and validation."""

import enum
from collections import deque
from collections.abc import Iterator, Mapping, Sequence, Set
from typing import ClassVar, Self

import pydantic
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import EnvironmentError, EnvironmentErrors, error_scope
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
    InputContractConfig,
    VariableConfig,
)
from donna.machine.caches import caches
from donna.machine.calls import BindingSource, ChildOutput, InputBindings, OperationCall, SourceTypes, SourceValues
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
from donna.machine.tasks import OperationVisit, Task, VariableValues
from donna.presentation import DiagramPresentation, OperationDiagramConfig

type VariableDeclarations = Mapping[VariableName, VariableDeclaration[object]]
type NamedVariableDeclaration = tuple[VariableName, VariableDeclaration[object]]


class FsmMode(enum.StrEnum):
    start = "start"
    normal = "normal"
    final = "final"


class Transition(BaseEntity):
    """One route declared by the owning section.

    The field identifies the route in diagnostics. An external caller supplies inputs
    when inputs_from is None. Automatic routes map destination inputs to source names.
    Use an empty mapping for automatic entry without explicit bindings.
    """

    destination_id: SectionId
    field: str
    inputs_from: InputBindings | None

    @classmethod
    def automatic(cls, field: str, route: OperationCall) -> Self:
        return cls(destination_id=route.id, field=field, inputs_from=route.inputs_from)


class FlowRoute(BaseEntity):
    """Describe when a transition is taken without changing its execution.

    The primitive supplies a plain-text condition name when one applies.
    Set is_failure independently of the name for routes that handle failures.
    """

    transition: Transition
    condition: str | None = None
    is_failure: bool = False


class SectionFlow(BaseEntity):
    """Declared routes, referenced hints and data passed to and from a section.

    Both mappings use the destination name as the key. Script inputs use argument
    or environment fields, while child workflows use their own variable names.
    """

    routes: list[FlowRoute]
    hints: list[SectionId] = pydantic.Field(default_factory=list)
    inputs_from: Mapping[str, BindingSource] = pydantic.Field(default_factory=dict)
    outputs_from: Mapping[VariableName, str] = pydantic.Field(default_factory=dict)
    child: ArtifactId | None = None


class VariableScopeMeta(ArtifactSectionMeta):
    """Variables declared by a section and inputs it accepts on entry."""

    extra_sources: ClassVar[Mapping[VariableName, VariableTypeName]] = {}
    vars: VariableDeclarations = pydantic.Field(default_factory=dict)
    inputs: list[VariableName] = pydantic.Field(default_factory=list)

    def provides_value(self, name: VariableName) -> bool:
        """Check a declaration at transition time. By default only inputs and defaults provide values."""
        return self.vars[name].default is not None or name in self.inputs

    def source_types(self, workflow_vars: VariableDeclarations) -> SourceTypes:
        """Expose variables and extra sources available when this section hands off control."""
        types: dict[BindingSource, VariableTypeName] = {
            name: declaration.type.name for name, declaration in workflow_vars.items() if name not in self.vars
        }
        types.update(
            (name, declaration.type.name) for name, declaration in self.vars.items() if self.provides_value(name)
        )
        for name, extra_type in self.extra_sources.items():
            if name in workflow_vars or name in self.vars:
                # An ambiguous source cannot supply an argument.
                types.pop(name, None)
            else:
                types[name] = extra_type
        return types

    def bindings_to_check(
        self, destination_inputs: Sequence[VariableName], inputs_from: InputBindings
    ) -> InputBindings:
        """Return the input-to-source mapping for validation. Only explicit bindings assign values."""
        return inputs_from

    def local_values(self, visit_values: VariableValues) -> VariableValues:
        """Return local sources for this transition. Workflow values live on the task."""
        return {}

    def source_values[Source: BindingSource](
        self,
        workflow_values: VariableValues,
        visit_values: VariableValues,
        extra_sources: Mapping[Source, VariableValue[object]],
        workflow_updates: Mapping[VariableName, VariableValue[object]],
    ) -> SourceValues:
        """Read all arguments from one snapshot after captures and before any argument assignment."""
        sources: dict[BindingSource, VariableValue[object]] = dict(workflow_values.items())
        sources.update(self.local_values(visit_values).items())
        sources.update(extra_sources.items())
        sources.update(workflow_updates.items())
        return sources


class WorkflowMeta(VariableScopeMeta):
    """Declarations can have different value types. Only format values parsed by the corresponding type."""

    start: OperationCall | None = None
    outputs: list[VariableName] = pydantic.Field(default_factory=list)

    def bindings_to_check(
        self, destination_inputs: Sequence[VariableName], inputs_from: InputBindings
    ) -> InputBindings:
        # At entry, unbound workflow inputs must already have startup values.
        implicit = {name: name for name in destination_inputs if name in self.vars}
        return {**implicit, **inputs_from}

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
    diagram: OperationDiagramConfig = pydantic.Field(default_factory=OperationDiagramConfig)
    fsm_mode: FsmMode = FsmMode.normal
    vars: dict[VariableName, VariableConfig] = pydantic.Field(default_factory=dict)
    contract: InputContractConfig = pydantic.Field(default_factory=InputContractConfig)

    def resolve_diagram(self, title: str) -> DiagramPresentation:
        return self.diagram.resolve(title, is_endpoint=self.fsm_mode is FsmMode.final)


class OperationMeta(VariableScopeMeta):
    """Pass vars=config.vars and inputs=config.contract.inputs when building metadata for workflow validation.

    Include each route in allowed_transitions, even when several share a destination.
    Declare any additional binding sources and their types in extra_sources.
    Their names must be distinct from workflow and operation variables.
    List each referenced variable once, in order of first use in the body followed by the executable script.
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
        """Check variable declarations during workflow validation without requiring assigned values."""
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
    inputs_from: InputBindings
    outputs_from: dict[VariableName, VariableName]

    @pydantic.field_validator("allowed_transitions")
    @classmethod
    def validate_continuation(cls, transitions: list[Transition]) -> list[Transition]:
        if len(transitions) != 1 or transitions[0].inputs_from is None:
            raise ValueError("A workflow call requires exactly one automatic transition.")
        return transitions

    def child_input_types(self, workflow_vars: VariableDeclarations) -> SourceTypes:
        """Only variables available before the child starts can supply its arguments."""
        return super().source_types(workflow_vars)

    def source_types(self, workflow_vars: VariableDeclarations) -> SourceTypes:
        """A returned value can initialize a local that had no input or default."""
        types = dict(self.child_input_types(workflow_vars))
        for name in self.outputs_from:
            if name in self.vars:
                types[name] = self.vars[name].type.name
        return types

    @staticmethod
    def output_sources[Value](outputs: Mapping[VariableName, Value]) -> dict[BindingSource, Value]:
        """Give each child output the same key for its declared type and returned value."""
        return {ChildOutput(name=name): value for name, value in outputs.items()}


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
    """Check routes that depend only on this artifact, including every outcome of a script.

    For a WorkflowCallMeta section, use validate_workflow_call with the child artifact.
    Its declared outputs supply the continuation's additional sources.
    """
    assert isinstance(section.meta, OperationMeta)
    errors: EnvironmentErrors = []
    for transition in section.meta.allowed_transitions:
        errors.extend(validate_transition(artifact, section, transition).err() or [])
    if errors:
        return Err(errors)
    return Ok(None)


@unwrap_to_error
def validate_transition(
    artifact: Artifact, source: ArtifactSection, transition: Transition, *, extra_sources: SourceTypes | None = None
) -> Result[None]:
    """Check a route using the section's own sources plus any types supplied by another artifact."""
    destination = _transition_destination(artifact, source.id, transition).unwrap()
    if transition.inputs_from is None:
        return Ok(None)

    assert isinstance(source.meta, VariableScopeMeta)
    workflow_vars = _workflow_variables(artifact).unwrap()
    sources = source.meta.source_types(workflow_vars)
    if extra_sources:
        sources = {**sources, **extra_sources}

    problems = {
        name: "This local input has no default or argument."
        for name in destination.inputs
        if name in destination.vars and destination.vars[name].default is None and name not in transition.inputs_from
    }
    for name, variable in source.meta.bindings_to_check(destination.inputs, transition.inputs_from).items():
        reason = _binding_problem(destination, workflow_vars, sources, name, variable)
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
    destination: OperationMeta,
    workflow_vars: VariableDeclarations,
    sources: SourceTypes,
    name: VariableName,
    variable: BindingSource,
) -> str | None:
    if name not in destination.inputs:
        return "The destination must list this input in `contract.inputs`."
    target = destination.vars.get(name, workflow_vars.get(name))
    if target is None:
        return "The destination operation or workflow must declare this input."
    source_type = sources.get(variable)
    if source_type is None:
        return f"Source `{variable}` is unavailable at this transition."
    if source_type != target.type.name:
        return f"Source `{variable}` has type `{source_type}` but this input has type `{target.type.name}`."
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


def _workflow_input_problem(
    sources: SourceTypes,
    child: WorkflowMeta,
    input_name: VariableName,
    variable: BindingSource,
) -> str | None:
    if input_name not in child.inputs:
        return "The child does not list this input in `contract.inputs`."
    source_type = sources.get(variable)
    if source_type is None:
        return f"`{variable}` is unavailable before the child starts. Use a caller variable here."
    expected = child.vars[input_name].type.name
    if source_type != expected:
        return f"`{variable}` has type `{source_type}` but the child input has type `{expected}`."
    return None


def _workflow_input_errors(
    section: ArtifactSection, workflow_vars: VariableDeclarations, child: WorkflowMeta
) -> Iterator[RunWorkflowInvalidInput]:
    call = section.meta
    assert isinstance(call, WorkflowCallMeta)
    sources = call.child_input_types(workflow_vars)
    for input_name, variable in call.inputs_from.items():
        reason = _workflow_input_problem(sources, child, input_name, variable)
        if reason is None:
            continue
        yield RunWorkflowInvalidInput(
            artifact_id=section.artifact_id,
            section_id=section.id,
            workflow_id=call.workflow_id,
            input_name=input_name,
            variable_name=variable,
            reason=reason,
        )


def _workflow_output_errors(
    caller: Artifact,
    section: ArtifactSection,
    workflow_vars: VariableDeclarations,
    output_types: Mapping[VariableName, VariableTypeName],
) -> Iterator[EnvironmentError]:
    call = section.meta
    assert isinstance(call, WorkflowCallMeta)
    for name, output in call.outputs_from.items():
        target = call.vars.get(name, workflow_vars.get(name))
        if output not in output_types:
            reason = "The child must list this output in `contract.outputs`."
        elif target is None:
            reason = "The calling operation or its workflow must declare this variable."
        elif output_types[output] != target.type.name:
            reason = (
                f"The child output has type `{output_types[output]}` but the target has type `{target.type.name}`."
            )
        else:
            continue
        yield RunWorkflowInvalidOutput(
            artifact_id=section.artifact_id,
            section_id=section.id,
            workflow_id=call.workflow_id,
            output_name=output,
            variable_name=name,
            reason=reason,
        )

    [route] = call.allowed_transitions
    result = validate_transition(caller, section, route, extra_sources=call.output_sources(output_types))
    yield from result.err() or []


@unwrap_to_error
def validate_workflow_call(caller: Artifact, section: ArtifactSection, child: Artifact) -> Result[None]:
    """Check child inputs against caller variables, then captures and the continuation against child outputs."""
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
    errors.extend(_workflow_output_errors(caller, section, workflow_vars, output_types))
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

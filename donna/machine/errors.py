from typing import Annotated, ClassVar

import pydantic

from donna.core import errors as core_errors
from donna.domain.artifact_ids import ArtifactId, ArtifactSectionId
from donna.domain.entities import VariableTypeName, WorkflowDepth
from donna.domain.ids import SectionId, VariableName
from donna.domain.internal_ids import ActionRequestId
from donna.domain.variable_types import BUILTIN_TYPES
from donna.machine.calls import BindingSource

# Diagnostics show the reference as written. Saved calls keep structured keys for child outputs.
type _DiagnosticSource = Annotated[BindingSource, pydantic.PlainSerializer(str, return_type=str, when_used="json")]


class InternalError(core_errors.InternalError):
    """Base class for internal errors in donna.machine."""


class PrimitiveMethodUnsupported(InternalError):
    message_template: ClassVar[str] = "Primitive '{primitive_name}' does not support {method_name}."


class SessionStateStatusInvalid(InternalError):
    message_template: ClassVar[str] = "Session state status is invalid."


class UnsupportedFormatterMode(InternalError):
    message_template: ClassVar[str] = "Formatter for mode '{mode}' is not implemented."


class EnvironmentError(core_errors.EnvironmentError):
    """Base class for environment errors in donna.machine."""


class UnknownVariableType(EnvironmentError):
    code: str = "donna.workflows.unknown_variable_type"
    message: str = "Unknown variable type `{error.variable_type}`."
    ways_to_fix: list[str] = [f"Use one of {', '.join(BUILTIN_TYPES)}."]
    variable_type: VariableTypeName


class DuplicateVariableReference(EnvironmentError):
    code: str = "donna.workflows.duplicate_variable_reference"
    message: str = "Variable `{error.variable_name}` appears more than once in this list."
    ways_to_fix: list[str] = ["Keep only one occurrence of the name in this list."]
    variable_name: VariableName


class UnexpectedWorkflowInput(EnvironmentError):
    code: str = "donna.workflows.unexpected_input"
    message: str = "The workflow does not list `{error.variable_name}` in its `contract.inputs`."
    ways_to_fix: list[str] = ["Remove this input. For `donna run`, omit `--var {error.variable_name}=VALUE`."]
    variable_name: VariableName


class MissingWorkflowInput(EnvironmentError):
    code: str = "donna.workflows.missing_input"
    message: str = "The workflow requires a value for `{error.variable_name}` of type `{error.variable_type}`."
    ways_to_fix: list[str] = ["Supply this input. For `donna run`, add `--var {error.variable_name}=VALUE`."]
    variable_name: VariableName
    variable_type: VariableTypeName


class InvalidWorkflowInputValue(EnvironmentError):
    code: str = "donna.workflows.invalid_input_value"
    message: str = "Workflow input `{error.variable_name}` of type `{error.variable_type}` expects {error.expected}."
    ways_to_fix: list[str] = ["Correct the value. For `donna run`, update `--var {error.variable_name}=VALUE`."]
    variable_name: VariableName
    variable_type: VariableTypeName
    expected: str


class WorkflowInputTypeMismatch(EnvironmentError):
    code: str = "donna.workflows.input_type_mismatch"
    message: str = (
        "Workflow input `{error.variable_name}` requires type `{error.variable_type}` "
        "but received `{error.actual_type}`."
    )
    ways_to_fix: list[str] = ["Supply a `VariableValue` of type `{error.variable_type}`."]
    variable_name: VariableName
    variable_type: VariableTypeName
    actual_type: VariableTypeName


class MissingWorkflowOutput(EnvironmentError):
    code: str = "donna.workflows.missing_output"
    message: str = (
        "Workflow `{error.workflow_id}` cannot finish because output `{error.variable_name}` "
        "of type `{error.variable_type}` has no value."
    )
    ways_to_fix: list[str] = [
        "Supply the missing output with `donna continue --var {error.variable_name}=VALUE` "
        "using the same global options."
    ]
    workflow_id: ArtifactSectionId
    variable_name: VariableName
    variable_type: VariableTypeName


class WorkflowOutputTypeMismatch(EnvironmentError):
    code: str = "donna.workflows.output_type_mismatch"
    message: str = (
        "Workflow `{error.workflow_id}` cannot finish because output `{error.variable_name}` "
        "requires type `{error.variable_type}` but has type `{error.actual_type}`."
    )
    ways_to_fix: list[str] = [
        "Replace the output with `donna continue --var {error.variable_name}=VALUE` using the same global options."
    ]
    workflow_id: ArtifactSectionId
    variable_name: VariableName
    variable_type: VariableTypeName
    actual_type: VariableTypeName


class SessionStateNotInitialized(EnvironmentError):
    code: str = "donna.machine.session_state_not_initialized"
    message: str = "Session state is not initialized."
    ways_to_fix: list[str] = ["Run `donna new-session` to create fresh session state."]


class SessionStateUnreadable(EnvironmentError):
    code: str = "donna.machine.session_state_unreadable"
    message: str = "The saved session is invalid. {error.reason}"
    ways_to_fix: list[str] = ["Restore a valid copy of the session file and check that its workflows still match."]
    reason: str


class SessionStateChangedExternally(EnvironmentError):
    code: str = "donna.machine.session_state_changed_externally"
    message: str = "Session state changed after Donna loaded it in the current process."
    ways_to_fix: list[str] = [
        "Stop the current operation and reload the session state before continuing.",
        "Avoid running multiple Donna processes that mutate the same session at the same time.",
    ]


class WorkflowDepthExceeded(EnvironmentError):
    code: str = "donna.machine.workflow_depth_exceeded"
    message: str = (
        "Cannot start workflow `{error.workflow_id}` at depth {error.attempted_depth}. "
        "The configured limit is {error.max_workflow_depth}."
    )
    ways_to_fix: list[str] = [
        "For a queued `run_workflow` call, check for unintended recursion. If the depth is intentional, "
        "raise `max_workflow_depth` to at least {error.attempted_depth} in the active configuration file. "
        "Retry the call with `donna continue`.",
        "For a rejected `donna run`, finish existing workflows or raise the limit, then repeat the command.",
    ]
    workflow_id: ArtifactSectionId
    attempted_depth: WorkflowDepth
    max_workflow_depth: WorkflowDepth


class NoPendingRetry(EnvironmentError):
    code: str = "donna.machine.no_pending_retry"
    message: str = "`donna continue --var` requires a failed operation in the active workflow."
    ways_to_fix: list[str] = [
        "Check `donna status` for `failed_operation_id`. Use `donna continue` alone for other queued work.",
    ]


class UndeclaredRetryVariable(EnvironmentError):
    code: str = "donna.workflows.undeclared_retry_variable"
    message: str = "Variable `{error.variable_name}` is outside the scope of failed operation `{error.operation_id}`."
    ways_to_fix: list[str] = [
        "Use a name declared by the workflow or this operation, or omit `--var {error.variable_name}=VALUE`.",
    ]
    operation_id: ArtifactSectionId
    variable_name: VariableName


class ActionRequestNotFound(EnvironmentError):
    code: str = "donna.machine.action_request_not_found"
    message: str = "Action request `{error.request_id}` was not found in the current session state."
    ways_to_fix: list[str] = ["Use an action request id from `donna details` output."]
    request_id: ActionRequestId


class InvalidOperationTransition(EnvironmentError):
    code: str = "donna.machine.invalid_operation_transition"
    message: str = "Operation `{error.operation_id}` cannot transition to `{error.next_operation_id}`."
    ways_to_fix: list[str] = [
        "Check the next operation id for typos.",
        "Use one of the allowed transitions listed in the action request.",
    ]
    operation_id: ArtifactSectionId
    next_operation_id: ArtifactSectionId


class UnexpectedOperationInput(EnvironmentError):
    code: str = "donna.workflows.unexpected_operation_input"
    message: str = "Operation `{error.operation_id}` does not list `{error.variable_name}` in its `contract.inputs`."
    ways_to_fix: list[str] = ["Omit `--var {error.variable_name}=VALUE` from `donna complete-action-request`."]
    operation_id: ArtifactSectionId
    variable_name: VariableName


class MissingOperationInput(EnvironmentError):
    code: str = "donna.workflows.missing_operation_input"
    message: str = (
        "Operation `{error.operation_id}` requires input `{error.variable_name}` of type `{error.variable_type}`."
    )
    ways_to_fix: list[str] = ["Add `--var {error.variable_name}=VALUE` to `donna complete-action-request`."]
    operation_id: ArtifactSectionId
    variable_name: VariableName
    variable_type: VariableTypeName


class InvalidOperationInputValue(EnvironmentError):
    code: str = "donna.workflows.invalid_operation_input_value"
    message: str = (
        "Variable `{error.variable_name}` of type `{error.variable_type}` for operation `{error.operation_id}` "
        "expects {error.expected}."
    )
    ways_to_fix: list[str] = ["Correct the value in `--var {error.variable_name}=VALUE` and repeat the command."]
    operation_id: ArtifactSectionId
    variable_name: VariableName
    variable_type: VariableTypeName
    expected: str


class PrimitiveInvalidImportPath(EnvironmentError):
    code: str = "donna.machine.primitive_invalid_import_path"
    message: str = "Primitive `{error.import_path}` is not a valid import path."
    ways_to_fix: list[str] = ["Use a full Python import path, e.g. `package.module.primitive_instance`."]
    import_path: str


class PrimitiveModuleNotImportable(EnvironmentError):
    code: str = "donna.machine.primitive_module_not_importable"
    message: str = "Primitive module `{error.module_path}` is not importable."
    ways_to_fix: list[str] = [
        "Check the module path for typos.",
        "Check specifications for the correct primitive to use.",
        (
            "Check the module exists and is importable in the current environment. "
            "If not, ask the developer to install it."
        ),
    ]
    module_path: str


class PrimitiveNotAvailable(EnvironmentError):
    code: str = "donna.machine.primitive_not_available"
    message: str = "Primitive `{error.import_path}` is not available in module `{error.module_path}`."
    ways_to_fix: list[str] = [
        "Check the primitive name for typos.",
        "Ensure you are using the correct module for the desired primitive.",
        "Check specifications for the correct primitive to use.",
    ]
    import_path: str
    module_path: str


class PrimitiveNotPrimitive(EnvironmentError):
    code: str = "donna.machine.primitive_not_primitive"
    message: str = "`{error.import_path}` does not identify a section kind."
    ways_to_fix: list[str] = [
        "Check the section's `kind` or the `[defaults]` table in `donna.toml`. Use "
        "`donna.lib.workflow` for H1 or `donna.lib.request_action` for an H2 action request.",
        "See `donna -p llm skill workflows` for examples of section kinds and template directives.",
        "For a custom kind, point to an instance of `donna.machine.primitives.Primitive`.",
    ]
    import_path: str


class ArtifactValidationError(EnvironmentError):
    artifact_id: ArtifactId
    section_id: SectionId | None = None


class LocalVariableShadowsWorkflowVariable(ArtifactValidationError):
    code: str = "donna.workflows.local_variable_shadows_workflow_variable"
    message: str = "Operation `{error.section_id}` and the workflow both declare `{error.variable_name}`."
    ways_to_fix: list[str] = ["Rename the local variable or remove its declaration from the operation."]
    variable_name: VariableName


class UndeclaredOperationInput(ArtifactValidationError):
    code: str = "donna.workflows.undeclared_operation_input"
    message: str = (
        "Undeclared variable `{error.variable_name}` in `contract.inputs` of operation `{error.section_id}`."
    )
    ways_to_fix: list[str] = [
        "Check the name or remove the input from `contract.inputs`.",
        'If the name is not reserved, set `type` under `[vars."{error.variable_name}"]` in the operation or workflow.',
    ]
    variable_name: VariableName


class UndeclaredTaskVariable(ArtifactValidationError):
    code: str = "donna.workflows.undeclared_task_variable"
    message: str = (
        "Operation `{error.artifact_id}:{error.section_id}` uses variable `{error.variable_name}`, "
        "but neither this operation nor its workflow declares the variable."
    )
    ways_to_fix: list[str] = [
        "Check the name. Scripts reserve `stdout` and `stderr` for their output streams.",
        'Set `type` under `[vars."{error.variable_name}"]` in this operation (H2) or the workflow (H1).',
        "To share another operation's local value, move its declaration to the workflow "
        "or pass the value to an input of this operation.",
    ]
    variable_name: VariableName


class UnassignedTaskVariable(EnvironmentError):
    code: str = "donna.workflows.unassigned_task_variable"
    message: str = "Operation `{error.operation_id}` cannot run because variable `{error.variable_name}` has no value."
    ways_to_fix: list[str] = [
        "Retry the operation with `donna continue --var '{error.variable_name}=VALUE'` using the same global options."
    ]
    operation_id: ArtifactSectionId
    variable_name: VariableName


class WorkflowSectionNotWorkflow(ArtifactValidationError):
    code: str = "donna.workflows.section_not_workflow"
    message: str = "Section `{error.section_id}` is not a workflow section."
    ways_to_fix: list[str] = [
        "Use `donna.lib.workflow` for the H1 or have the custom primitive return `WorkflowMeta`."
    ]


class RunWorkflowMissingInput(ArtifactValidationError):
    code: str = "donna.workflows.run_workflow_missing_input"
    message: str = (
        "Operation `{error.artifact_id}:{error.section_id}` cannot call `{error.workflow_id}`. "
        "The child requires input `{error.variable_name}` of type `{error.variable_type}`."
    )
    ways_to_fix: list[str] = [
        "Add `{error.variable_name}=source` to the arguments of the `child` call. "
        "Replace `source` with the name of a caller variable of type `{error.variable_type}`.",
        "Alternatively, give the child input a default.",
    ]
    workflow_id: ArtifactId
    variable_name: VariableName
    variable_type: VariableTypeName


class RunWorkflowInvalidInput(ArtifactValidationError):
    code: str = "donna.workflows.run_workflow_invalid_input"
    message: str = (
        "Operation `{error.artifact_id}:{error.section_id}` cannot supply argument `{error.input_name}` "
        "to `{error.workflow_id}`. {error.reason}"
    )
    ways_to_fix: list[str] = [
        "Pass a caller variable to a child input of the same type listed in `contract.inputs`.",
        "For a local source, give it a default or supply it through the calling operation's `contract.inputs`.",
    ]
    workflow_id: ArtifactId
    input_name: VariableName
    variable_name: _DiagnosticSource
    reason: str


class RunWorkflowUnassignedInput(EnvironmentError):
    code: str = "donna.workflows.run_workflow_unassigned_input"
    message: str = (
        "Operation `{error.artifact_id}:{error.section_id}` did not start `{error.workflow_id}`. "
        "Caller variable `{error.variable_name}` for argument `{error.input_name}` has no value."
    )
    ways_to_fix: list[str] = [
        "Retry the call with `donna continue --var '{error.variable_name}=VALUE'` using the same global options."
    ]
    artifact_id: ArtifactId
    section_id: SectionId
    workflow_id: ArtifactId
    input_name: VariableName
    variable_name: VariableName


class RunWorkflowInvalidOutput(ArtifactValidationError):
    code: str = "donna.workflows.run_workflow_invalid_output"
    message: str = (
        "Operation `{error.artifact_id}:{error.section_id}` cannot capture output `{error.output_name}` "
        "from `{error.workflow_id}` in `{error.variable_name}`. {error.reason}"
    )
    ways_to_fix: list[str] = [
        "In `capture`, assign a declared child output to a caller variable of the same type.",
        "If the child is waiting at `finish`, restore the declarations for the saved capture and retry "
        "with `donna continue`.",
    ]
    workflow_id: ArtifactId
    output_name: VariableName
    variable_name: VariableName
    reason: str


class NoActionDestinations(ArtifactValidationError):
    code: str = "donna.workflows.no_action_destinations"
    message: str = "The pending action in `{error.artifact_id}:{error.section_id}` has no available destinations."
    ways_to_fix: list[str] = ["Restore the operation and its action choices, then run `donna details`."]


class InvalidTransitionDestination(ArtifactValidationError):
    code: str = "donna.workflows.invalid_transition_destination"
    message: str = (
        "Section `{error.section_id}` uses `{error.field}` to enter `{error.destination_id}`, "
        "which is not an operation in this workflow."
    )
    ways_to_fix: list[str] = ["Use the id of an existing H2 operation in this workflow."]
    field: str
    destination_id: SectionId


class InvalidTransitionBinding(ArtifactValidationError):
    code: str = "donna.workflows.invalid_transition_binding"
    message: str = (
        "Section `{error.section_id}` uses `{error.field}` to enter `{error.destination_id}`. "
        "Invalid argument `{error.input_name}`. {error.reason}"
    )
    ways_to_fix: list[str] = [
        "In the `{error.field}` call, use `{error.input_name}=source` with a source of the same type.",
        "Use `child:NAME` only in the `next` call of `run_workflow`. Check the child's `contract.outputs` "
        "with `donna describe`.",
        "For a saved return, restore the output required by the saved call and retry with `donna continue`.",
        "If you omit a required local argument, give the destination input a default.",
    ]
    field: str
    destination_id: SectionId
    input_name: VariableName
    reason: str


class UnassignedTransitionSource(ArtifactValidationError):
    code: str = "donna.workflows.unassigned_transition_source"
    message: str = (
        "Section `{error.section_id}` cannot follow `{error.field}` to `{error.destination_id}`. "
        "Input `{error.input_name}` needs a value from `{error.variable_name}`."
    )
    ways_to_fix: list[str] = [
        "{error.retry_hint}",
        "Retrying a script with `donna continue` runs it again and can repeat its external effects.",
    ]
    field: str
    destination_id: SectionId
    input_name: VariableName
    variable_name: _DiagnosticSource

    @property
    def retry_hint(self) -> str:
        if isinstance(self.variable_name, VariableName):
            return f"To supply the missing value on retry, use `donna continue --var {self.variable_name}=VALUE`."
        return f"Check that the operation supplies `{self.variable_name}` before the transition runs."


class DuplicateSectionId(ArtifactValidationError):
    code: str = "donna.artifacts.duplicate_section_id"
    message: str = "Section ID `{error.section_id}` occurs more than once in `{error.artifact_id}`."
    ways_to_fix: list[str] = [
        "Give each section a unique ID, including text sections. Update references to any renamed section.",
        "If the H1 omits its ID, check `defaults.primary_section_id` in `donna.toml`. Its default is `primary`.",
    ]


class MultiplePrimarySectionsError(ArtifactValidationError):
    code: str = "donna.artifacts.multiple_primary_sections"
    message: str = "Artifact must have exactly one primary section, found multiple: `{error.primary_sections}`"
    ways_to_fix: list[str] = ["Keep a single primary section in the artifact."]
    primary_sections: list[SectionId]


class ArtifactPrimarySectionMissing(ArtifactValidationError):
    code: str = "donna.artifacts.primary_section_missing"
    message: str = "Artifact must have exactly one primary section, found none."
    ways_to_fix: list[str] = ["Keep a single primary section in the artifact."]


class ArtifactSectionNotFound(ArtifactValidationError):
    code: str = "donna.artifacts.section_not_found"
    message: str = "Section `{error.section_id}` is not available in artifact `{error.artifact_id}`."
    ways_to_fix: list[str] = ["Check the section id for typos.", "Ensure the section exists in the artifact."]

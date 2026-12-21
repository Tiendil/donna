import functools
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Callable, ParamSpec

from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.output import output
from llm_tool_cli.protocol.cell_shortcuts import operation_succeeded

from donna.domain.artifact_ids import ArtifactId, ArtifactSectionId
from donna.domain.ids import VariableName
from donna.domain.internal_ids import ActionRequestId
from donna.machine import errors as machine_errors
from donna.machine.caches import caches
from donna.machine.context import execution_context
from donna.machine.state import ConsistentState, MutableState, run_work_units
from donna.machine.state_transitions import prepare_retry_assignments, prepare_workflow_start
from donna.machine.templates import RENDER_CONTEXT_VIEW
from donna.workspaces import sessions as workspace_sessions


@contextmanager
def active_task_scope(state: ConsistentState | None = None) -> Iterator[None]:
    """Bind the saved active task without creating a session.

    Bind execution_context before entering this scope. Pass a saved snapshot
    or bind the machine caches to load one. If the load returns an environment
    error, the scope has no task ID.
    """
    if state is None:
        state = caches.get().state.load().ok()
    task = state.current_task if state is not None else None
    execution = execution_context.get().replace(current_task_id=task.id if task is not None else None)
    with execution_context.scope(execution):
        yield


@unwrap_to_error
def load_state(*, save_if_missing: bool = True) -> Result[ConsistentState]:
    """Load the session or return empty state. Skip the initial save when checking a retry submission."""
    loaded = caches.get().state.load()

    if loaded.is_ok():
        return Ok(loaded.unwrap())

    errors = loaded.unwrap_err()
    if not all(isinstance(error, machine_errors.SessionStateNotInitialized) for error in errors):
        return Err(errors)

    state = MutableState.build().freeze()
    if save_if_missing:
        caches.get().state.save(state).unwrap()
    return Ok(state)


@unwrap_to_error
def _save_state(state: ConsistentState) -> Result[None]:
    caches.get().state.save(state).unwrap()
    return Ok(None)


@unwrap_to_error
def _emit_state() -> Result[None]:
    state = load_state().unwrap()
    return output.get().emit(state.details_cells().unwrap())


P = ParamSpec("P")


def _session_required(
    func: Callable[P, Result[None]],
) -> Callable[P, Result[None]]:
    # TODO: refactor to catch domain exception from load_state
    #       when we implement domain exceptions
    @functools.wraps(func)
    @unwrap_to_error
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> Result[None]:
        load_state().unwrap()
        return func(*args, **kwargs)

    return wrapper


@unwrap_to_error
def new_session() -> Result[None]:
    state = MutableState.build().freeze()
    _save_state(state).unwrap()

    with active_task_scope(state):
        output.get().journal("Created new session state.").unwrap()

    return output.get().emit([operation_succeeded("Created new session state.")])


@unwrap_to_error
def clear() -> Result[None]:
    workspace_sessions.reset_dir()
    return output.get().emit([operation_succeeded("Cleared session.")])


@unwrap_to_error
def continue_(assignments: Mapping[VariableName, str] | None = None) -> Result[None]:
    """Advance the active workflow or retry its failed visit once.

    Only on retry, map workflow or local variable names to replacement text.
    Rejected assignments leave the session unchanged. Accepted values remain saved
    even if execution fails again. Omit assignments to keep all saved values.
    """
    state = load_state(save_if_missing=not assignments).unwrap()
    if assignments:
        changes = prepare_retry_assignments(state.get_next_work_unit(), assignments).unwrap()
        mutator = state.mutator()
        mutator.apply_changes(changes)
        state = mutator.freeze()
        _save_state(state).unwrap()

    run_work_units(state, retry_first=True).unwrap()
    return _emit_state()


@_session_required
@unwrap_to_error
def status() -> Result[None]:
    return output.get().emit([load_state().unwrap().status_cell()])


@_session_required
@unwrap_to_error
def details() -> Result[None]:
    return _emit_state()


@unwrap_to_error
def start_workflow(artifact_id: ArtifactId, inputs: Mapping[VariableName, str]) -> Result[None]:
    """Validate the workflow and its text inputs before loading or creating session state.

    Bind the workspace configuration for the depth check even when using custom caches.
    """
    workflow = caches.get().artifacts.load(artifact_id, RENDER_CONTEXT_VIEW).unwrap()
    start = prepare_workflow_start(workflow, inputs).unwrap()

    state = load_state().unwrap()
    mutator = state.mutator()
    with active_task_scope(state):
        mutator.apply_changes([start])
    state = mutator.freeze()
    _save_state(state).unwrap()
    run_work_units(state).unwrap()
    return _emit_state()


@_session_required
@unwrap_to_error
def complete_action_request(
    request_id: ActionRequestId, next_operation_id: ArtifactSectionId, inputs: Mapping[VariableName, str]
) -> Result[None]:
    """Complete a request with text inputs for the selected operation. Pass {} to omit all inputs.

    Correct rejected inputs and resubmit the same request. Once accepted, the operation
    and its values are saved before execution. Use continue_() to retry a failed operation
    when its task is active.
    """
    mutator = load_state().unwrap().mutator()
    task_id = mutator.complete_action_request(request_id, next_operation_id, inputs).unwrap()
    state = mutator.freeze()
    _save_state(state).unwrap()
    if state.is_task_active(task_id):
        run_work_units(state).unwrap()
    return _emit_state()

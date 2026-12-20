import functools
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Callable, ParamSpec

from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.output import output
from llm_tool_cli.protocol.cell_shortcuts import operation_succeeded

from donna.domain.artifact_ids import ArtifactId, ArtifactSectionId, split_artifact_section_id
from donna.domain.ids import VariableName
from donna.domain.internal_ids import ActionRequestId
from donna.machine import errors as machine_errors
from donna.machine.caches import caches
from donna.machine.context import execution_context
from donna.machine.operations import OperationMeta, prepare_workflow_start
from donna.machine.state import ConsistentState, MutableState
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
def load_state() -> Result[ConsistentState]:
    loaded = caches.get().state.load()

    if loaded.is_ok():
        return Ok(loaded.unwrap())

    errors = loaded.unwrap_err()
    if not any(isinstance(error, machine_errors.SessionStateNotInitialized) for error in errors):
        return Err(errors)

    state = MutableState.build().freeze()
    caches.get().state.save(state).unwrap()
    return Ok(state)


@unwrap_to_error
def _save_state(state: ConsistentState) -> Result[None]:
    caches.get().state.save(state).unwrap()
    return Ok(None)


@unwrap_to_error
def _state_run(mutator: MutableState) -> Result[None]:
    while mutator.has_work():
        mutator.execute_next_work_unit().unwrap()
        _save_state(mutator.freeze()).unwrap()

    return Ok(None)


@unwrap_to_error
def _emit_state() -> Result[None]:
    return output.get().emit(load_state().unwrap().details_cells())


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


@_session_required
@unwrap_to_error
def continue_() -> Result[None]:
    mutator = load_state().unwrap().mutator()
    _state_run(mutator).unwrap()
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
    """Validate the workflow and its text inputs before loading or creating session state."""
    workflow = caches.get().artifacts.load(artifact_id, RENDER_CONTEXT_VIEW).unwrap()
    start = prepare_workflow_start(workflow, inputs).unwrap()

    state = load_state().unwrap()
    mutator = state.mutator()
    with active_task_scope(state):
        mutator.apply_changes([start])
    _save_state(mutator.freeze()).unwrap()
    _state_run(mutator).unwrap()
    return _emit_state()


@unwrap_to_error
def _validate_operation_transition(
    state: MutableState, request_id: ActionRequestId, next_operation_id: ArtifactSectionId
) -> Result[None]:
    operation_id = state.get_action_request(request_id).unwrap().operation_id
    operation = caches.get().artifacts.load_section_for_view(operation_id).unwrap()
    assert isinstance(operation.meta, OperationMeta)

    next_operation_parts = split_artifact_section_id(next_operation_id)
    assert next_operation_parts is not None

    if (
        next_operation_parts.artifact_id != operation.artifact_id
        or next_operation_parts.section_id not in operation.meta.allowed_transitions
    ):
        return Err(
            [machine_errors.InvalidOperationTransition(operation_id=operation_id, next_operation_id=next_operation_id)]
        )

    return Ok(None)


@_session_required
@unwrap_to_error
def complete_action_request(request_id: ActionRequestId, next_operation_id: ArtifactSectionId) -> Result[None]:
    mutator = load_state().unwrap().mutator()
    _validate_operation_transition(mutator, request_id, next_operation_id).unwrap()
    task_id = mutator.complete_action_request(request_id, next_operation_id).unwrap()
    _save_state(mutator.freeze()).unwrap()
    if mutator.is_task_active(task_id):
        _state_run(mutator).unwrap()
    return _emit_state()

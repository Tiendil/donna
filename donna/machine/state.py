import copy
from collections.abc import Mapping
from typing import Self, Sequence

import pydantic
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import EnvironmentErrors
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.output import output
from llm_tool_cli.protocol.logic_cells.base import LogicCell

from donna.domain.artifact_ids import ArtifactSectionId
from donna.domain.entities import WorkflowDepth
from donna.domain.ids import VariableName
from donna.domain.internal_ids import ActionRequestId, TaskId, WorkUnitId
from donna.machine import errors as machine_errors
from donna.machine.action_requests import ActionRequest
from donna.machine.caches import caches
from donna.machine.changes import (
    Change,
    ChangeMarkWorkUnitAwaitingRetry,
    ChangeRemoveActionRequest,
    ChangeRemoveTask,
    ChangeRemoveWorkUnit,
)
from donna.machine.context import execution_context
from donna.machine.operations import get_workflow_meta, variable_defaults
from donna.machine.state_transitions import prepare_action_transition
from donna.machine.tasks import OperationVisit, Task, VariableValues, WorkflowReturn, WorkUnit
from donna.protocol import SessionStateCell


class BaseState(BaseEntity):
    tasks: list[Task]
    work_units: list[WorkUnit]
    action_requests: list[ActionRequest]
    started: bool
    last_id: int

    def has_work(self) -> bool:
        """The active task has queued work, including a visit waiting for an explicit retry."""
        return self.get_next_work_unit() is not None

    def status_cell(self) -> SessionStateCell:
        unit = self.get_next_work_unit()
        return SessionStateCell(
            started=self.started,
            tasks=len(self.tasks),
            queued_work_units=len(self.work_units),
            can_continue=unit is not None,
            pending_action_requests=len(self.action_requests),
            failed_operation_id=unit.visit.operation_id if unit is not None and unit.awaiting_retry else None,
        )

    @unwrap_to_error
    def details_cells(self) -> Result[list[LogicCell]]:
        """Build the status and pending requests in order for the current saved session.

        Bind the machine caches and project configuration when requests are pending.
        """
        cells: list[LogicCell] = [self.status_cell()]
        for request in self.action_requests:
            cells.extend(request.to_cells().unwrap())
        return Ok(cells)

    ###########
    # Accessors
    ###########

    @property
    def current_task(self) -> Task | None:
        if not self.tasks:
            return None

        return self.tasks[-1]

    def is_task_active(self, task_id: TaskId) -> bool:
        task = self.current_task
        return task is not None and task.id == task_id

    def get_task(self, task_id: TaskId) -> Task:
        """Resolve a task known to belong to this session, including a suspended task."""
        task = next((task for task in self.tasks if task.id == task_id), None)
        assert task is not None
        return task

    def get_work_unit(self, work_unit_id: WorkUnitId) -> WorkUnit:
        """Resolve a visit known to be queued in this session, including one on a suspended task."""
        unit = next((unit for unit in self.work_units if unit.id == work_unit_id), None)
        assert unit is not None
        return unit

    def get_action_request(self, request_id: ActionRequestId) -> Result[ActionRequest]:
        for request in self.action_requests:
            if request.id == request_id:
                return Ok(request)

        return Err([machine_errors.ActionRequestNotFound(request_id=request_id)])

    def get_next_work_unit(self) -> WorkUnit | None:
        """The shared queue preserves insertion order within each task."""
        for work_unit in self.work_units:
            if self.is_task_active(work_unit.visit.task_id):
                return work_unit

        return None


class ConsistentState(BaseState):

    @classmethod
    def from_saved_bytes(cls, content: bytes) -> Result[Self]:
        """Decode a saved session from UTF-8 JSON."""
        try:
            return Ok(cls.from_json(content.decode("utf-8")))
        except (UnicodeDecodeError, pydantic.ValidationError) as exc:
            error = machine_errors.SessionStateUnreadable(reason="Expected valid UTF-8 session JSON.")
            return Err([error.with_cause(exc)])

    def mutator(self) -> "MutableState":
        return MutableState.model_validate(copy.deepcopy(self.model_dump()))


class MutableState(BaseState):
    model_config = pydantic.ConfigDict(frozen=False)

    @classmethod
    def build(cls) -> "MutableState":
        return cls(
            tasks=[],
            action_requests=[],
            work_units=[],
            started=False,
            last_id=0,
        )

    def freeze(self) -> ConsistentState:
        return ConsistentState.model_validate(copy.deepcopy(self.model_dump()))

    ################
    # Ids generation
    ################

    def _next_id_number(self) -> int:
        self.last_id += 1
        return self.last_id

    def next_task_id(self) -> TaskId:
        return TaskId.build(self._next_id_number())

    def next_work_unit_id(self) -> WorkUnitId:
        return WorkUnitId.build(self._next_id_number())

    def next_action_request_id(self) -> ActionRequestId:
        return ActionRequestId.build(self._next_id_number())

    ##########
    # Mutators
    ##########

    def mark_started(self) -> None:
        self.started = True

    def add_action_request(self, action_request: ActionRequest) -> None:
        full_request = action_request.replace(id=self.next_action_request_id())

        output.get().journal(f"Request agent action `{full_request.title}`", actor_id="donna").unwrap()

        self.action_requests.append(full_request)

    def add_work_unit(self, work_unit: WorkUnit) -> None:
        self.work_units.append(work_unit)

    def add_task(self, task: Task) -> None:
        self.tasks.append(task)

    def remove_action_request(self, request_id: ActionRequestId) -> None:
        self.action_requests = [request for request in self.action_requests if request.id != request_id]

    def remove_work_unit(self, work_unit_id: WorkUnitId) -> None:
        self.work_units = [unit for unit in self.work_units if unit.id != work_unit_id]

    def remove_task(self, task_id: TaskId) -> None:
        self.tasks = [task for task in self.tasks if task.id != task_id]

    def apply_changes(self, changes: Sequence[Change]) -> None:
        for change in changes:
            change.apply_to(self)

    ####################
    # Complex operations
    ####################

    @unwrap_to_error
    def complete_action_request(
        self, request_id: ActionRequestId, next_operation_id: ArtifactSectionId, inputs: Mapping[VariableName, str]
    ) -> Result[TaskId]:
        """Check the selected operation and its text inputs, then queue it for the issuing task.

        Bind the machine caches, output and execution context. Save the resulting state
        before running any work. The returned ID identifies the task to resume.
        """
        action_request = self.get_action_request(request_id).unwrap()
        task = self.get_task(action_request.task_id)
        changes = prepare_action_transition(task, action_request.operation_id, next_operation_id, inputs).unwrap()
        changes.append(ChangeRemoveActionRequest(action_request_id=request_id))

        with execution_context.scope(execution_context.get().replace(current_task_id=task.id)):
            output.get().journal(f"Complete agent action `{action_request.title}`").unwrap()
            self.apply_changes(changes)
        return Ok(task.id)

    @unwrap_to_error
    def start_workflow(
        self,
        primary_section_id: ArtifactSectionId,
        inputs: VariableValues,
        *,
        return_to: WorkflowReturn,
    ) -> Result[None]:
        """Start a validated workflow by its primary section ID with valid typed inputs.

        Bind the workspace configuration, machine caches, output and execution context.
        Pass ReturnToCli() for CLI results or ReturnToCaller with the suspended visit and its bindings.
        Exceeding the configured depth limit leaves the state and journal unchanged.
        """
        from donna.workspaces.config import config

        limit = config.get().max_workflow_depth
        attempted_depth = WorkflowDepth(len(self.tasks) + 1)
        if attempted_depth > limit:
            error = machine_errors.WorkflowDepthExceeded(
                workflow_id=primary_section_id, attempted_depth=attempted_depth, max_workflow_depth=limit
            )
            return Err([error])

        primary_section = caches.get().artifacts.load_section_for_view(primary_section_id).unwrap()
        meta = get_workflow_meta(primary_section).unwrap()
        variables = variable_defaults(meta.vars) | inputs

        output.get().journal(f"Start workflow `{primary_section.title}`").unwrap()

        task = Task.build(
            id=self.next_task_id(), workflow_id=primary_section_id, variables=variables, return_to=return_to
        )
        self.add_task(task)
        visit = OperationVisit(task_id=task.id, operation_id=primary_section_id, variables={})
        self.add_work_unit(WorkUnit.build(id=self.next_work_unit_id(), visit=visit))
        self.mark_started()
        return Ok(None)

    def finish_workflow(self, task_id: TaskId) -> None:
        """Check every output and prepare the return before recording a successful finish."""
        task = self.get_task(task_id)
        workflow = caches.get().artifacts.load_section_for_view(task.workflow_id).unwrap()
        meta = get_workflow_meta(workflow).unwrap()
        outputs = meta.collect_outputs(task.workflow_id, task.variables).unwrap()
        changes = task.return_to.prepare_return(self, outputs).unwrap()

        output.get().journal(f"Finish workflow `{workflow.title}`").unwrap()

        changes.append(ChangeRemoveTask(task_id=task_id))
        self.apply_changes(changes)

    @unwrap_to_error
    def execute_next_work_unit(self) -> Result[None]:
        """Execute one queued visit. The caller decides when to retry.

        Save this mutator only on success. On failure, discard it and use a fresh mutator
        of the last saved state to apply ChangeMarkWorkUnitAwaitingRetry if needed.
        """
        next_work_unit = self.get_next_work_unit()
        assert next_work_unit is not None
        current_task = self.current_task
        assert current_task is not None

        with execution_context.scope(execution_context.get().replace(current_work_unit_id=next_work_unit.id)):
            changes = next_work_unit.run(current_task).unwrap()
        changes.append(ChangeRemoveWorkUnit(work_unit_id=next_work_unit.id))

        # A change can switch tasks. The whole batch belongs to the task that ran the operation.
        with execution_context.scope(execution_context.get().replace(current_task_id=current_task.id)):
            self.apply_changes(changes)

        return Ok(None)


def _record_failure(state: ConsistentState, unit: WorkUnit, errors: EnvironmentErrors) -> Result[None]:
    # Applying changes can fail midway. Mark the visit on the last saved state.
    if not unit.awaiting_retry:
        mutator = state.mutator()
        mutator.apply_changes([ChangeMarkWorkUnitAwaitingRetry(work_unit_id=unit.id)])
        saved = caches.get().state.save(mutator.freeze())
        if saved.is_err():
            return Err(errors + saved.unwrap_err())
    return Err(errors)


@unwrap_to_error
def run_work_units(state: ConsistentState, *, retry_first: bool = False) -> Result[None]:
    """Run queued visits from the last saved state and save each successful transition.

    Bind the machine caches, output and execution context before calling.
    Also bind the workspace configuration if a visit can start a workflow.
    The input snapshot stays unchanged. Load the resulting state from the state cache.

    A visit awaiting retry stops execution unless it is the first visit and retry_first is set.
    On execution failure, mark the visit for retry on the last saved state.
    If saving the retry marker also fails, return both errors.
    """
    mutator = state.mutator()
    while (unit := state.get_next_work_unit()) is not None:
        if unit.awaiting_retry and not retry_first:
            break
        retry_first = False
        result = mutator.execute_next_work_unit()
        if result.is_err():
            return _record_failure(state, unit, result.unwrap_err())
        state = mutator.freeze()
        caches.get().state.save(state).unwrap()

    return Ok(None)

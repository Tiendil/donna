import copy
from collections.abc import Mapping
from typing import Sequence, cast

import pydantic
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.output import output
from llm_tool_cli.protocol.logic_cells.base import LogicCell

from donna.domain.artifact_ids import ArtifactSectionId
from donna.domain.ids import VariableName
from donna.domain.internal_ids import ActionRequestId, InternalId, TaskId, WorkUnitId
from donna.machine import errors as machine_errors
from donna.machine.action_requests import ActionRequest
from donna.machine.caches import caches
from donna.machine.changes import (
    Change,
    ChangeRemoveActionRequest,
    ChangeRemoveTask,
    ChangeRemoveWorkUnit,
)
from donna.machine.context import execution_context
from donna.machine.operations import get_workflow_meta, prepare_action_transition, variable_defaults
from donna.machine.tasks import Task, VariableValues, WorkUnit
from donna.protocol import SessionStateCell


class BaseState(BaseEntity):
    tasks: list[Task]
    work_units: list[WorkUnit]
    action_requests: list[ActionRequest]
    started: bool
    last_id: int

    def has_work(self) -> bool:
        """Only work belonging to the active task can run."""
        return self.get_next_work_unit() is not None

    def status_cell(self) -> SessionStateCell:
        return SessionStateCell(
            started=self.started,
            tasks=len(self.tasks),
            queued_work_units=len(self.work_units),
            can_continue=self.has_work(),
            pending_action_requests=len(self.action_requests),
        )

    @unwrap_to_error
    def details_cells(self) -> Result[list[LogicCell]]:
        """Build the status and pending requests in order for the current saved session.

        Bind the machine caches and project configuration when requests are pending.
        """
        return Ok([self.status_cell(), *(request.to_cell().unwrap() for request in self.action_requests)])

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

    def get_action_request(self, request_id: ActionRequestId) -> Result[ActionRequest]:
        for request in self.action_requests:
            if request.id == request_id:
                return Ok(request)

        return Err([machine_errors.ActionRequestNotFound(request_id=request_id)])

    def get_next_work_unit(self) -> WorkUnit | None:
        """The shared queue preserves insertion order within each task."""
        for work_unit in self.work_units:
            if self.is_task_active(work_unit.task_id):
                return work_unit

        return None


class ConsistentState(BaseState):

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

    def next_id(self, prefix: str) -> InternalId:
        self.last_id += 1
        new_id = InternalId.build(prefix, self.last_id)
        return new_id

    def next_task_id(self) -> TaskId:
        return cast(TaskId, self.next_id("T"))

    def next_work_unit_id(self) -> WorkUnitId:
        return cast(WorkUnitId, self.next_id("WU"))

    def next_action_request_id(self) -> ActionRequestId:
        return cast(ActionRequestId, self.next_id("AR"))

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

    def start_workflow(self, primary_section_id: ArtifactSectionId, inputs: VariableValues) -> None:
        """Start a validated workflow by its primary section ID with valid typed inputs."""
        primary_section = caches.get().artifacts.load_section_for_view(primary_section_id).unwrap()
        meta = get_workflow_meta(primary_section).unwrap()
        variables = variable_defaults(meta.vars) | inputs

        output.get().journal(f"Start workflow `{primary_section.title}`").unwrap()

        task = Task.build(id=self.next_task_id(), workflow_id=primary_section_id, variables=variables)
        self.add_task(task)
        self.add_work_unit(
            WorkUnit.build(id=self.next_work_unit_id(), task_id=task.id, operation_id=primary_section_id)
        )
        self.mark_started()

    def finish_workflow(self, task_id: TaskId) -> None:
        task = self.current_task
        assert task is not None
        workflow = caches.get().artifacts.load_section_for_view(task.workflow_id).unwrap()

        output.get().journal(f"Finish workflow `{workflow.title}`").unwrap()

        changes = [ChangeRemoveTask(task_id=task_id)]
        self.apply_changes(changes)

    @unwrap_to_error
    def execute_next_work_unit(self) -> Result[None]:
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

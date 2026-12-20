from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

import pydantic
from llm_tool_cli.core.entities import BaseEntity

from donna.domain.artifact_ids import ArtifactSectionId
from donna.domain.entities import VariableValue
from donna.domain.ids import VariableName
from donna.domain.internal_ids import ActionRequestId, TaskId, WorkUnitId
from donna.machine.action_requests import ActionRequest
from donna.machine.tasks import VariableValues, WorkUnit

if TYPE_CHECKING:
    from donna.machine.state import MutableState


class Change(BaseEntity, ABC):
    @abstractmethod
    def apply_to(self, state: "MutableState") -> None: ...  # noqa: E704


class ChangeFinishTask(Change):
    task_id: TaskId

    def apply_to(self, state: "MutableState") -> None:
        state.finish_workflow(self.task_id)


class ChangeAddWorkUnit(Change):
    task_id: TaskId
    operation_id: ArtifactSectionId
    variables: VariableValues = pydantic.Field(default_factory=dict)

    def apply_to(self, state: "MutableState") -> None:
        work_unit = WorkUnit.build(
            id=state.next_work_unit_id(),
            task_id=self.task_id,
            operation_id=self.operation_id,
            variables=self.variables,
        )
        state.add_work_unit(work_unit)


class ChangeStartWorkflow(Change):
    """Start a validated workflow with typed inputs that satisfy its input contract.

    Supply the full ID of the primary section and only the caller's assignments.
    The machine resolves the section through the artifact cache and applies its defaults at startup.
    Return the change from an operation or apply it with the workspace configuration, caches,
    output and the saved task's execution context bound. Use @unwrap_to_error to propagate
    depth, lookup and journal failures.
    """

    primary_section_id: ArtifactSectionId
    inputs: VariableValues

    def apply_to(self, state: "MutableState") -> None:
        state.start_workflow(self.primary_section_id, self.inputs).unwrap()


class ChangeRemoveTask(Change):
    task_id: TaskId

    def apply_to(self, state: "MutableState") -> None:
        state.remove_task(self.task_id)


class ChangeAddActionRequest(Change):
    action_request: ActionRequest

    def apply_to(self, state: "MutableState") -> None:
        state.add_action_request(self.action_request)


class ChangeRemoveActionRequest(Change):
    action_request_id: ActionRequestId

    def apply_to(self, state: "MutableState") -> None:
        state.remove_action_request(self.action_request_id)


class ChangeRemoveWorkUnit(Change):
    work_unit_id: WorkUnitId

    def apply_to(self, state: "MutableState") -> None:
        state.remove_work_unit(self.work_unit_id)


class ChangeMarkWorkUnitAwaitingRetry(Change):
    """Apply to a fresh mutator of the last saved state after a failed visit."""

    work_unit_id: WorkUnitId

    def apply_to(self, state: "MutableState") -> None:
        for index, unit in enumerate(state.work_units):
            if unit.id == self.work_unit_id:
                state.work_units[index] = unit.replace(awaiting_retry=True)
                return


class ChangeSetTaskVariable(Change):
    task_id: TaskId
    name: VariableName
    value: VariableValue[object]

    def apply_to(self, state: "MutableState") -> None:
        state.get_task(self.task_id).variables[self.name] = self.value


class ChangeSetWorkUnitVariable(Change):
    """Set a validated local variable on an existing visit without reinitializing it."""

    work_unit_id: WorkUnitId
    name: VariableName
    value: VariableValue[object]

    def apply_to(self, state: "MutableState") -> None:
        unit = next((unit for unit in state.work_units if unit.id == self.work_unit_id), None)
        assert unit is not None
        unit.variables[self.name] = self.value

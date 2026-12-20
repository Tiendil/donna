import pytest

from donna.domain.ids import VariableName
from donna.domain.internal_ids import TaskId
from donna.machine.changes import (
    ChangeAddActionRequest,
    ChangeAddTask,
    ChangeAddWorkUnit,
    ChangeFinishTask,
    ChangeRemoveActionRequest,
    ChangeRemoveTask,
    ChangeRemoveWorkUnit,
    ChangeSetTaskVariable,
)
from donna.machine.tests import make
from donna.machine.tests.helpers import MachineServices, services_scope


class TestChangeAddTask:
    def test_apply_to__adds_task_initial_work_unit_and_marks_started(self) -> None:
        state = make.mutable_state(started=False)

        ChangeAddTask(operation_id=make.PRIMARY_OPERATION_ID, variables=make.variables(count=0)).apply_to(state)

        assert state.started
        assert len(state.tasks) == 1
        assert state.tasks[0].id == "T-1-b"
        assert state.tasks[0].variables == make.variables(count=0)
        assert len(state.work_units) == 1
        assert state.work_units[0].id == "WU-2-c"
        assert state.work_units[0].task_id == state.tasks[0].id
        assert state.work_units[0].operation_id == make.PRIMARY_OPERATION_ID
        assert state.work_units[0].variables == {}


class TestChangeFinishTask:
    def test_apply_to__finishes_workflow_for_task(self) -> None:
        task = make.task()
        state = make.mutable_state(tasks=[task])
        machine_context = MachineServices(artifact=make.artifact(), state=state.freeze())

        with services_scope(machine_context):
            ChangeFinishTask(task_id=task.id).apply_to(state)

        assert state.tasks == []
        assert [
            cell.model_dump(include={"message", "actor_id"}) for cell in machine_context.output.journal_records
        ] == [{"message": "Finish workflow `Workflow`", "actor_id": "human"}]


class TestChangeAddWorkUnit:
    def test_apply_to__adds_work_unit_with_next_id(self) -> None:
        state = make.mutable_state(last_id=2)

        ChangeAddWorkUnit(task_id=make.TASK_ID, operation_id=make.SECONDARY_OPERATION_ID).apply_to(state)

        assert len(state.work_units) == 1
        assert state.work_units[0].id == "WU-3-d"
        assert state.work_units[0].task_id == make.TASK_ID
        assert state.work_units[0].operation_id == make.SECONDARY_OPERATION_ID

    def test_apply_to__keeps_variables_local_to_the_new_visit(self) -> None:
        task = make.task()
        state = make.mutable_state(tasks=[task])
        ChangeAddWorkUnit(
            task_id=task.id, operation_id=make.SECONDARY_OPERATION_ID, variables=make.variables(message="  fix this\n")
        ).apply_to(state)
        ChangeAddWorkUnit(task_id=task.id, operation_id=make.SECONDARY_OPERATION_ID).apply_to(state)

        first, second = state.work_units
        assert first.variables[VariableName("message")].value == "  fix this\n"
        assert second.variables == {}
        assert state.tasks[0].variables == {}


class TestChangeAddActionRequest:
    def test_apply_to__delegates_to_state_action_request_addition(self) -> None:
        state = make.mutable_state(last_id=2)
        request = make.action_request(id=None)
        machine_context = MachineServices(state=state.freeze())
        with services_scope(machine_context):
            ChangeAddActionRequest(action_request=request).apply_to(state)

        assert state.action_requests == [request.replace(id=make.ACTION_REQUEST_ID)]


class TestChangeRemoveActionRequest:
    def test_apply_to__removes_matching_action_request(self) -> None:
        state = make.mutable_state(action_requests=[make.action_request()])

        ChangeRemoveActionRequest(action_request_id=make.ACTION_REQUEST_ID).apply_to(state)

        assert state.action_requests == []


class TestChangeRemoveWorkUnit:
    def test_apply_to__removes_matching_work_unit(self) -> None:
        state = make.mutable_state(work_units=[make.work_unit()])

        ChangeRemoveWorkUnit(work_unit_id=make.WORK_UNIT_ID).apply_to(state)

        assert state.work_units == []


class TestChangeRemoveTask:
    def test_apply_to__removes_matching_task(self) -> None:
        state = make.mutable_state(tasks=[make.task()])

        ChangeRemoveTask(task_id=make.TASK_ID).apply_to(state)

        assert state.tasks == []


class TestChangeSetTaskVariable:
    def test_apply_to__updates_matching_task_variable(self) -> None:
        target = make.task(id=make.TASK_ID)
        other = make.task(id=TaskId("T-2-c"))
        state = make.mutable_state(tasks=[target, other])

        name = VariableName("answer")
        value = make.variable(42)
        ChangeSetTaskVariable(task_id=make.TASK_ID, name=name, value=value).apply_to(state)

        assert state.tasks[0].variables == {name: value}
        assert state.tasks[1].variables == {}

    def test_apply_to__raises_when_task_is_missing(self) -> None:
        state = make.mutable_state(tasks=[make.task(id=TaskId("T-2-c"))])

        with pytest.raises(AssertionError):
            ChangeSetTaskVariable(task_id=make.TASK_ID, name=VariableName("answer"), value=make.variable(42)).apply_to(
                state
            )

        assert state.tasks[0].variables == {}

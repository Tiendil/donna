import pytest
from llm_tool_cli.core.errors import EnvironmentError
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from pytest_mock import MockerFixture

from donna.domain.ids import VariableName
from donna.domain.internal_ids import TaskId, WorkUnitId
from donna.machine.artifacts import VariableConfig
from donna.machine.changes import (
    ChangeAddActionRequest,
    ChangeAddWorkUnit,
    ChangeEmitWorkflowResult,
    ChangeFinishTask,
    ChangeMarkWorkUnitAwaitingRetry,
    ChangeRemoveActionRequest,
    ChangeRemoveTask,
    ChangeRemoveWorkUnit,
    ChangeSetTaskVariable,
    ChangeSetWorkUnitVariable,
    ChangeStartWorkflow,
)
from donna.machine.operations import WorkflowMeta
from donna.machine.tasks import OperationVisit, ReturnToCli
from donna.machine.tests import make
from donna.machine.tests.helpers import MachineServices, services_scope
from donna.workspaces.tests.fixtures import default_workspace_config

__all__ = ["default_workspace_config"]


@pytest.mark.usefixtures("default_workspace_config")
class TestChangeStartWorkflow:
    def test_apply_to__overrides_defaults_and_keeps_variables_local_to_the_new_task(self) -> None:
        x, y = VariableName("x"), VariableName("y")
        workflow = WorkflowMeta(
            vars={
                x: VariableConfig.model_validate({"type": "integer", "default": 1}),
                y: make.string_config(default="child"),
            },
            inputs=[x],
        )
        parent = make.task().replace(variables=make.variables(x=42, y="parent"))
        state = make.mutable_state(tasks=[parent], last_id=2)
        artifact = make.artifact([make.artifact_section(primary=True, meta=workflow)])
        change = ChangeStartWorkflow(
            primary_section_id=make.PRIMARY_OPERATION_ID, inputs={x: parent.variables[x]}, return_to=ReturnToCli()
        )

        with services_scope(MachineServices(artifact=artifact, state=state.freeze())):
            change.apply_to(state)

        previous, current = state.tasks
        assert current.variables == make.variables(x=42, y="child")
        assert state.work_units[0].visit.variables == {}
        state.apply_changes([ChangeSetTaskVariable(task_id=current.id, name=x, value=make.variable(7))])
        assert current.variables == make.variables(x=7, y="child")
        assert previous.variables == make.variables(x=42, y="parent")


class TestChangeFinishTask:
    def test_apply_to__finishes_workflow_for_task(self) -> None:
        task = make.task()
        state = make.mutable_state(tasks=[task])
        workflow = make.artifact_section(primary=True, meta=WorkflowMeta())
        machine_context = MachineServices(artifact=make.artifact([workflow]), state=state.freeze())

        with services_scope(machine_context):
            ChangeFinishTask(task_id=task.id).apply_to(state)

        assert state.tasks == []
        assert [
            cell.model_dump(include={"message", "actor_id"}) for cell in machine_context.output.journal_records
        ] == [{"message": "Finish workflow `Workflow`", "actor_id": "human"}]


class TestChangeEmitWorkflowResult:
    def test_apply_to__propagates_the_delivery_failure(self, mocker: MockerFixture) -> None:
        state = make.mutable_state()
        services = MachineServices()
        error = EnvironmentError(code="unavailable", message="Output unavailable")
        mocker.patch.object(services.output, "emit", return_value=Err([error]))
        change = ChangeEmitWorkflowResult(outputs=make.variables(message="ready"))

        @unwrap_to_error
        def deliver() -> Result[None]:
            change.apply_to(state)
            return Ok(None)

        with services_scope(services):
            assert deliver().unwrap_err() == [error]


class TestChangeAddWorkUnit:
    def test_apply_to__adds_work_unit_with_next_id(self) -> None:
        state = make.mutable_state(last_id=2)
        visit = OperationVisit(task_id=make.TASK_ID, operation_id=make.SECONDARY_OPERATION_ID, variables={})

        ChangeAddWorkUnit(visit=visit).apply_to(state)

        [unit] = state.work_units
        assert unit.id == "WU-3-d"
        assert unit.visit == visit

    def test_apply_to__keeps_variables_local_to_the_new_visit(self) -> None:
        task = make.task()
        state = make.mutable_state(tasks=[task])
        visit = OperationVisit(
            task_id=task.id, operation_id=make.SECONDARY_OPERATION_ID, variables=make.variables(message="  fix this\n")
        )
        change = ChangeAddWorkUnit(visit=visit)
        state.apply_changes([change, change])

        first, second = state.work_units
        update = ChangeSetWorkUnitVariable(
            work_unit_id=second.id, name=VariableName("message"), value=make.variable("new")
        )
        update.apply_to(state)

        assert visit.variables == first.visit.variables == make.variables(message="  fix this\n")
        assert second.visit.variables == make.variables(message="new")
        assert state.tasks[0].variables == {}


class TestChangeMarkWorkUnitAwaitingRetry:
    def test_apply_to__marks_only_the_selected_visit_of_the_same_operation(self) -> None:
        parent = make.task()
        child = make.task(id=TaskId("T-3-d"))
        first = make.work_unit(task_id=parent.id, variables=make.variables(x="parent"))
        second = make.work_unit(id=WorkUnitId("WU-4-e"), task_id=child.id, variables=make.variables(x="child"))
        saved = make.mutable_state(tasks=[parent, child], work_units=[first, second], last_id=4).freeze()
        state = saved.mutator()

        ChangeMarkWorkUnitAwaitingRetry(work_unit_id=second.id).apply_to(state)

        assert state.work_units == [first, second.replace(awaiting_retry=True)]
        assert saved.work_units == [first, second]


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


class TestChangeSetWorkUnitVariable:
    def test_apply_to__updates_only_the_named_visit_of_the_same_operation(self) -> None:
        first = make.work_unit(variables=make.variables(x=1))
        second = make.work_unit(id=WorkUnitId("WU-3-d"), variables=make.variables(x=2, y="keep"))
        state = make.mutable_state(work_units=[first, second])

        change = ChangeSetWorkUnitVariable(work_unit_id=second.id, name=VariableName("x"), value=make.variable(3))
        change.apply_to(state)

        assert state.work_units[0].visit.variables == make.variables(x=1)
        assert state.work_units[1].visit.variables == make.variables(x=3, y="keep")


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

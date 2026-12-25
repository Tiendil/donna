import pytest
from llm_tool_cli.core.errors import EnvironmentError
from llm_tool_cli.core.result import Ok, Result
from pytest_mock import MockerFixture

from donna.domain.artifact_ids import artifact_section_id
from donna.domain.entities import VariableType, VariableValue
from donna.domain.ids import VariableName
from donna.domain.internal_ids import TaskId, WorkUnitId
from donna.machine.calls import OperationCall
from donna.machine.changes import Change, ChangeSetTaskVariable
from donna.machine.context import ExecutionContext, execution_context
from donna.machine.errors import UnassignedTaskVariable
from donna.machine.operations import OperationMeta
from donna.machine.primitives import Primitive
from donna.machine.state import MutableState
from donna.machine.tasks import OperationVisit, ReturnToCaller, ReturnToCli, Task, WorkUnit
from donna.machine.tests import make
from donna.machine.tests.helpers import MachineServices, native_values, services_scope
from donna.protocol import WorkflowResultCell


class _VariableSettingOperation(Primitive):
    def execute_section(
        self,
        task: Task,
        unit: WorkUnit,
        artifact: object,
        section_id: object,
    ) -> Result[list[Change]]:
        variables = make.variables(
            unit_id=str(unit.id), section_id=str(section_id), execution=execution_context.get().to_json()
        )
        return Ok(
            [ChangeSetTaskVariable(task_id=task.id, name=name, value=value) for name, value in variables.items()]
        )


class TestReturnToCli:
    def test_prepare_return__empty_outputs_require_no_changes(self) -> None:
        assert ReturnToCli().prepare_return(make.mutable_state(), {}).unwrap() == []

    def test_prepare_return__defers_delivery_until_the_changes_are_applied(self) -> None:
        state = make.mutable_state()
        services = MachineServices()
        outputs = make.variables(count=0, message="")

        with services_scope(services):
            changes = ReturnToCli().prepare_return(state, outputs).unwrap()
            assert services.output.cells == []
            state.apply_changes(changes)

        [result] = services.output.cells
        assert isinstance(result, WorkflowResultCell)
        assert result.outputs == outputs


class TestReturnToCaller:
    @pytest.fixture
    def target(self) -> ReturnToCaller:
        return ReturnToCaller(
            caller=OperationVisit(
                task_id=make.TASK_ID, operation_id=artifact_section_id(make.ARTIFACT_ID, "call"), variables={}
            ),
            outputs_from={VariableName("x"): VariableName("x")},
            next_operation_id=OperationCall.model_validate({"id": "next", "inputs_from": {"copy": "x"}}),
        )

    @pytest.fixture
    def state(self, target: ReturnToCaller) -> MutableState:
        caller = make.task()
        child = make.task(id=TaskId("T-3-d")).replace(return_to=target)
        active = make.work_unit(id=WorkUnitId("WU-4-e"), task_id=child.id)
        return make.mutable_state(tasks=[caller, child], work_units=[active], last_id=4)

    def test_prepare_return__queues_the_callers_next_visit_only_when_applied(
        self, target: ReturnToCaller, state: MutableState
    ) -> None:
        before = state.freeze()
        [active] = before.work_units

        with services_scope(MachineServices(artifact=make.recursive_workflow(), state=before)):
            changes = target.prepare_return(state, make.variables(x="ready")).unwrap()
            assert state.freeze() == before
            state.apply_changes(changes)

        remaining, resumed = state.work_units
        assert remaining == active
        assert resumed.visit.task_id == make.TASK_ID
        assert resumed.visit.operation_id == make.SECONDARY_OPERATION_ID
        assert resumed.visit.variables == make.variables(copy="ready")

    def test_prepare_return__preserves_the_saved_visit_and_propagates_the_caller_load_error(
        self, target: ReturnToCaller, state: MutableState
    ) -> None:
        before = state.freeze()
        failure = EnvironmentError(code="unavailable", message="Cannot load caller")

        with services_scope(MachineServices(artifact_error=[failure], state=before)):
            result = target.prepare_return(state, make.variables(x="ready"))

        assert result.unwrap_err() == [failure]
        assert state.freeze() == before


class TestTask:
    def test_build__creates_empty_variables(self) -> None:
        task = Task.build(id=TaskId("T-1-b"), workflow_id=make.PRIMARY_OPERATION_ID, return_to=ReturnToCli())

        assert task.variables == {}

    def test_build__copies_initial_values_for_each_workflow(self, mocker: MockerFixture) -> None:
        name = VariableName("items")
        items = [1]
        variables = {name: VariableValue[object](type=mocker.Mock(spec=VariableType), value=items)}

        task = Task.build(
            id=make.TASK_ID, workflow_id=make.PRIMARY_OPERATION_ID, variables=variables, return_to=ReturnToCli()
        )
        items.append(2)

        assert variables[name].value == [1, 2]
        assert task.variables[name].value == [1]


class TestWorkUnit:
    def test_build__creates_a_work_unit_without_a_pending_retry(self) -> None:
        visit = OperationVisit(task_id=make.TASK_ID, operation_id=make.PRIMARY_OPERATION_ID, variables={})

        unit = WorkUnit.build(id=make.WORK_UNIT_ID, visit=visit)

        assert unit.visit == visit
        assert not unit.awaiting_retry

    def test_build__deep_copies_variable_values(self, mocker: MockerFixture) -> None:
        name = VariableName("items")
        items = [1]
        variable = VariableValue[object](type=mocker.Mock(spec=VariableType), value=items)

        visit = OperationVisit(
            task_id=make.TASK_ID, operation_id=make.PRIMARY_OPERATION_ID, variables={name: variable}
        )

        unit = WorkUnit.build(id=make.WORK_UNIT_ID, visit=visit)
        items.append(2)

        assert visit.variables[name].value == [1, 2]
        assert unit.visit.variables[name].value == [1]

    @pytest.mark.parametrize(
        "outer",
        [
            ExecutionContext(),
            ExecutionContext(
                current_task_id=TaskId("T-8-i"),
                current_work_unit_id=WorkUnitId("WU-9-j"),
                current_operation_id=make.SECONDARY_OPERATION_ID,
            ),
        ],
    )
    def test_run__executes_operation_and_restores_scope(self, outer: ExecutionContext) -> None:
        task = make.task()
        unit = make.work_unit()
        artifact = make.artifact()
        primitive = _VariableSettingOperation()
        machine_context = MachineServices(
            artifact=artifact, primitive=primitive, state=make.mutable_state(tasks=[task]).freeze()
        )

        with services_scope(machine_context):
            with execution_context.scope(outer):
                result = unit.run(task)
                assert execution_context.get() == outer

        assert result.is_ok()
        changes = result.unwrap()
        state = make.mutable_state(tasks=[task])
        state.apply_changes(changes)
        assert native_values(state.tasks[0].variables) == {
            "unit_id": unit.id,
            "section_id": make.PRIMARY_SECTION_ID,
            "execution": outer.replace(
                current_task_id=task.id, current_operation_id=unit.visit.operation_id
            ).to_json(),
        }
        assert machine_context.artifacts.executed == [(make.ARTIFACT_ID, task, unit)]
        assert machine_context.primitives.resolved == [make.PRIMITIVE_PATH]
        record = machine_context.output.journal_records[0]
        assert record.current_task_id == task.id
        assert record.current_work_unit_id == outer.current_work_unit_id
        assert record.current_operation_id == unit.visit.operation_id
        assert [
            cell.model_dump(include={"message", "actor_id"}) for cell in machine_context.output.journal_records
        ] == [{"message": "Workflow", "actor_id": "donna"}]
        assert not execution_context.is_set()

    def test_run__accepts_empty_local_text_and_workflow_zero_in_the_operation_body(self) -> None:
        message, count = VariableName("message"), VariableName("count")
        meta = OperationMeta(
            allowed_transitions=[], vars={message: make.string_config()}, referenced_variables=[message, count]
        )
        artifact = make.artifact([make.artifact_section(id=make.SECONDARY_SECTION_ID, meta=meta)])
        task = make.task().replace(variables=make.variables(count=0))
        unit = make.work_unit(operation_id=make.SECONDARY_OPERATION_ID, variables=make.variables(message=""))

        with services_scope(MachineServices(artifact=artifact, primitive=_VariableSettingOperation())):
            result = unit.run(task)

        assert result.is_ok()

    def test_run__reports_the_first_unassigned_body_reference(self) -> None:
        x, y = VariableName("x"), VariableName("y")
        meta = OperationMeta(
            allowed_transitions=[],
            vars={x: make.string_config(), y: make.string_config()},
            referenced_variables=[y, x],
        )
        artifact = make.artifact([make.artifact_section(id=make.SECONDARY_SECTION_ID, meta=meta)])
        unit = make.work_unit(operation_id=make.SECONDARY_OPERATION_ID)

        with services_scope(MachineServices(artifact=artifact, primitive=_VariableSettingOperation())):
            result = unit.run(make.task())

        [error] = result.unwrap_err()
        assert isinstance(error, UnassignedTaskVariable)
        assert error.operation_id == make.SECONDARY_OPERATION_ID
        assert error.variable_name == y

    @pytest.mark.parametrize("source", ["artifact", "primitive"])
    def test_run__restores_scope_after_environment_error(self, source: str) -> None:
        failure = EnvironmentError(code="unavailable", message="Unavailable")
        machine_context = MachineServices(
            artifact=make.artifact(),
            artifact_error=[failure] if source == "artifact" else None,
            primitive_error=[failure] if source == "primitive" else None,
            state=make.mutable_state(tasks=[make.task()]).freeze(),
        )
        outer = ExecutionContext(
            current_work_unit_id=make.WORK_UNIT_ID, current_operation_id=make.SECONDARY_OPERATION_ID
        )

        with services_scope(machine_context):
            with execution_context.scope(outer):
                result = make.work_unit().run(make.task())
                assert result.unwrap_err() == [failure]
                assert execution_context.get() == outer

        assert not execution_context.is_set()

    def test_run__restores_scope_after_unexpected_exception(self, mocker: MockerFixture) -> None:
        failure = ValueError("unexpected defect")
        machine_context = MachineServices(
            artifact=make.artifact(),
            primitive=_VariableSettingOperation(),
            state=make.mutable_state(tasks=[make.task()]).freeze(),
        )
        mocker.patch.object(_VariableSettingOperation, "execute_section", side_effect=failure)
        outer = ExecutionContext(
            current_work_unit_id=make.WORK_UNIT_ID, current_operation_id=make.SECONDARY_OPERATION_ID
        )

        with services_scope(machine_context):
            with execution_context.scope(outer):
                with pytest.raises(ValueError) as caught:
                    make.work_unit().run(make.task())
                assert caught.value == failure
                assert execution_context.get() == outer

        assert not execution_context.is_set()

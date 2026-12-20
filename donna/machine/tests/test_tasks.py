import pytest
from llm_tool_cli.core.errors import EnvironmentError
from llm_tool_cli.core.result import Ok, Result
from pytest_mock import MockerFixture

from donna.domain.entities import VariableType, VariableValue
from donna.domain.ids import VariableName
from donna.domain.internal_ids import TaskId, WorkUnitId
from donna.machine.changes import Change, ChangeSetTaskVariable
from donna.machine.context import ExecutionContext, execution_context
from donna.machine.operations import OperationKind
from donna.machine.tasks import Task, WorkUnit
from donna.machine.tests import make
from donna.machine.tests.helpers import MachineServices, native_values, services_scope


class _VariableSettingOperation(OperationKind):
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


class TestTask:
    def test_build__creates_empty_variables(self) -> None:
        task = Task.build(id=TaskId("T-1-b"), workflow_id=make.PRIMARY_OPERATION_ID)

        assert task.variables == {}

    def test_build__copies_initial_values_for_each_workflow(self, mocker: MockerFixture) -> None:
        name = VariableName("items")
        items = [1]
        variables = {name: VariableValue[object](type=mocker.Mock(spec=VariableType), value=items)}

        task = Task.build(id=make.TASK_ID, workflow_id=make.PRIMARY_OPERATION_ID, variables=variables)
        items.append(2)

        assert variables[name].value == [1, 2]
        assert task.variables[name].value == [1]


class TestWorkUnit:
    def test_build__uses_empty_variables_by_default(self) -> None:
        unit = WorkUnit.build(
            id=WorkUnitId("WU-1-b"),
            task_id=TaskId("T-1-b"),
            operation_id=make.PRIMARY_OPERATION_ID,
        )

        assert unit.variables == {}

    def test_build__deep_copies_variable_values(self, mocker: MockerFixture) -> None:
        name = VariableName("items")
        items = [1]
        variable = VariableValue[object](type=mocker.Mock(spec=VariableType), value=items)

        unit = WorkUnit.build(
            id=WorkUnitId("WU-1-b"),
            task_id=TaskId("T-1-b"),
            operation_id=make.PRIMARY_OPERATION_ID,
            variables={name: variable},
        )
        items.append(2)

        assert variable.value == [1, 2]
        assert unit.variables[name].value == [1]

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
            "execution": outer.replace(current_task_id=task.id, current_operation_id=unit.operation_id).to_json(),
        }
        assert machine_context.artifacts.executed == [(make.ARTIFACT_ID, task, unit)]
        assert machine_context.primitives.resolved == [make.PRIMITIVE_PATH]
        record = machine_context.output.journal_records[0]
        assert record.current_task_id == task.id
        assert record.current_work_unit_id == outer.current_work_unit_id
        assert record.current_operation_id == unit.operation_id
        assert [
            cell.model_dump(include={"message", "actor_id"}) for cell in machine_context.output.journal_records
        ] == [{"message": "Workflow", "actor_id": "donna"}]
        assert not execution_context.is_set()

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

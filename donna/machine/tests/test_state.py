import json
from decimal import Decimal
from pathlib import Path

import pydantic
import pytest
from llm_tool_cli.config.project import ProjectConfig, project_config
from llm_tool_cli.core.errors import EnvironmentError
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.output.errors import JournalCommandFailed
from llm_tool_cli.paths import ProjectConfigPath
from pytest_mock import MockerFixture

from donna.domain.artifact_ids import artifact_section_id
from donna.domain.entities import VariableValue, WorkflowDepth
from donna.domain.ids import SectionId, VariableName
from donna.domain.internal_ids import ActionRequestId, TaskId, WorkUnitId
from donna.domain.variable_types import DecimalType, IntegerType, StringType
from donna.machine import errors as machine_errors
from donna.machine.action_requests import ActionRequest
from donna.machine.artifacts import Artifact, ArtifactSection, VariableConfig
from donna.machine.calls import OperationCall
from donna.machine.changes import (
    Change,
    ChangeAddActionRequest,
    ChangeFinishTask,
    ChangeMarkWorkUnitAwaitingRetry,
    ChangeSetTaskVariable,
    ChangeStartWorkflow,
)
from donna.machine.context import ExecutionContext, execution_context
from donna.machine.operations import OperationMeta, WorkflowMeta
from donna.machine.primitives import Primitive
from donna.machine.state import ConsistentState, MutableState, _record_failure, run_work_units
from donna.machine.tasks import ReturnToCaller, ReturnToCli, Task, WorkflowReturn, WorkUnit
from donna.machine.tests import make
from donna.machine.tests.helpers import MachineServices, native_values, services_scope
from donna.protocol import ActionRequestCell, SessionStateCell, WorkflowResultCell
from donna.workspaces import config as workspace_config
from donna.workspaces.tests.fixtures import default_workspace_config

__all__ = ["default_workspace_config"]


class _StateOperation(Primitive):
    def execute_section(
        self,
        task: Task,
        unit: WorkUnit,
        artifact: object,
        section_id: object,
    ) -> Result[list[Change]]:
        value = make.variable(execution_context.get().to_json())
        return Ok([ChangeSetTaskVariable(task_id=task.id, name=VariableName("execution"), value=value)])


class TestBaseState:
    def test_has_work__only_counts_work_for_the_active_task(self) -> None:
        parent = make.task()
        child = make.task(id=TaskId("T-3-d"))
        state = make.mutable_state(tasks=[parent, child], work_units=[make.work_unit(task_id=parent.id)])

        assert not state.has_work()
        assert state.status_cell().queued_work_units == 1
        state.remove_task(child.id)
        assert state.has_work()
        state.remove_work_unit(make.WORK_UNIT_ID)
        assert not state.has_work()

    def test_current_task__returns_last_task(self) -> None:
        first = make.task(id=make.TASK_ID)
        second = make.task(id=TaskId("T-2-c"))
        state = make.mutable_state(tasks=[first, second])

        assert state.current_task == second

    def test_current_task__returns_none_without_tasks(self) -> None:
        assert make.mutable_state(tasks=[]).current_task is None

    def test_is_task_active__only_the_top_task_is_active(self) -> None:
        parent = make.task()
        child = make.task(id=TaskId("T-2-c"))
        state = make.mutable_state(tasks=[parent, child])

        assert state.is_task_active(child.id)
        assert not state.is_task_active(parent.id)
        assert not MutableState.build().is_task_active(parent.id)

    def test_get_task__resolves_active_and_suspended_tasks_by_id(self) -> None:
        parent = make.task()
        child = make.task(id=TaskId("T-2-c"))
        state = make.mutable_state(tasks=[parent, child])

        assert state.get_task(parent.id) == parent
        assert state.get_task(child.id) == child

    def test_get_work_unit__resolves_active_and_suspended_visits_by_id(self) -> None:
        parent = make.task()
        child = make.task(id=TaskId("T-3-d"))
        waiting = make.work_unit(task_id=parent.id)
        active = make.work_unit(id=WorkUnitId("WU-4-e"), task_id=child.id)
        state = make.mutable_state(tasks=[parent, child], work_units=[waiting, active])

        assert state.get_work_unit(waiting.id) == waiting
        assert state.get_work_unit(active.id) == active

    def test_get_action_request__returns_matching_request(self) -> None:
        request = make.action_request()
        state = make.mutable_state(action_requests=[request])

        result = state.get_action_request(make.ACTION_REQUEST_ID)

        assert result.is_ok()
        assert result.unwrap() == request

    def test_get_action_request__reports_missing_request(self) -> None:
        result = make.mutable_state(action_requests=[]).get_action_request(make.ACTION_REQUEST_ID)

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, machine_errors.ActionRequestNotFound)
        assert error.request_id == make.ACTION_REQUEST_ID

    def test_get_next_work_unit__returns_first_unit_for_current_task(self) -> None:
        older_task = make.task(id=make.TASK_ID)
        current_task = make.task(id=TaskId("T-2-c"))
        older_unit = make.work_unit(task_id=older_task.id)
        current_unit = make.work_unit(id=WorkUnitId("WU-3-d"), task_id=current_task.id)
        state = make.mutable_state(tasks=[older_task, current_task], work_units=[older_unit, current_unit])

        assert state.get_next_work_unit() == current_unit

    def test_status_cell__captures_counts_and_started_flag(self) -> None:
        state = make.mutable_state(
            tasks=[make.task()], work_units=[make.work_unit()], action_requests=[make.action_request()], started=True
        )

        cell = state.status_cell()

        assert isinstance(cell, SessionStateCell)
        assert cell.started
        assert cell.can_continue
        assert cell.tasks == 1
        assert cell.queued_work_units == 1
        assert cell.pending_action_requests == 1

    def test_status_cell__captures_new_session(self) -> None:
        cell = MutableState.build().status_cell()

        assert not cell.started
        assert not cell.can_continue
        assert cell.tasks == cell.queued_work_units == cell.pending_action_requests == 0

    def test_details_cells__returns_only_status_without_pending_requests(self) -> None:
        state = MutableState.build().freeze()

        assert state.details_cells().unwrap() == [state.status_cell()]

    @pytest.fixture
    def details_artifact(self) -> Artifact:
        primary = make.artifact_section(primary=True, meta=WorkflowMeta())
        source = make.artifact_section(
            id=SectionId("ask"),
            meta=OperationMeta(allowed_transitions=make.goto_transitions(make.SECONDARY_SECTION_ID)),
        )
        target = make.artifact_section(id=make.SECONDARY_SECTION_ID, meta=OperationMeta(allowed_transitions=[]))
        return make.artifact([primary, source, target])

    def test_details_cells__includes_status_then_requests_in_order(self, details_artifact: Artifact) -> None:
        parent = make.task()
        child = make.task(id=TaskId("T-2-c"))
        first = make.action_request(operation_id=artifact_section_id(make.ARTIFACT_ID, "ask"), request="First")
        second = first.replace(id=ActionRequestId("AR-4-e"), task_id=child.id, request="Second")
        state = make.mutable_state(tasks=[parent, child], action_requests=[first, second]).freeze()
        services = MachineServices(artifact=details_artifact, state=state, primitive=Primitive())
        config = ProjectConfig(config_path=ProjectConfigPath(Path("/project/donna.toml")))

        with services_scope(services), project_config.scope(config):
            status, *requests = state.details_cells().unwrap()

        assert status == state.status_cell()
        for cell, request in zip(requests, [first, second], strict=True):
            assert isinstance(cell, ActionRequestCell)
            assert cell.action_request_id == request.id
            assert cell.request == request.request
            [transition] = cell.transitions
            assert transition.next_operation == make.SECONDARY_OPERATION_ID
            assert transition.inputs == []

    def test_details_cells__propagates_a_later_request_failure(self, details_artifact: Artifact) -> None:
        first = make.action_request(operation_id=artifact_section_id(make.ARTIFACT_ID, "ask"))
        missing = artifact_section_id(make.ARTIFACT_ID, "removed")
        second = first.replace(id=ActionRequestId("AR-4-e"), operation_id=missing)
        state = make.mutable_state(tasks=[make.task()], action_requests=[first, second]).freeze()
        services = MachineServices(artifact=details_artifact, state=state, primitive=Primitive())
        config = ProjectConfig(config_path=ProjectConfigPath(Path("/project/donna.toml")))

        with services_scope(services), project_config.scope(config):
            result = state.details_cells()

        assert result.unwrap_err() == [
            machine_errors.ArtifactSectionNotFound(artifact_id=make.ARTIFACT_ID, section_id=SectionId("removed"))
        ]


class TestConsistentState:
    def test_from_saved_bytes__restores_utf8_session(self) -> None:
        request = make.action_request(request="Café 日本語")
        state = make.mutable_state(tasks=[make.task()], action_requests=[request]).freeze()

        assert ConsistentState.from_saved_bytes(state.to_json().encode("utf-8")).unwrap() == state

    @pytest.mark.parametrize(
        ("data", "cause"),
        [
            (b"\xff", UnicodeDecodeError),
            (b'{"tasks":', pydantic.ValidationError),
            (b'{"tasks":false}', pydantic.ValidationError),
        ],
    )
    def test_from_saved_bytes__preserves_decode_failure(self, data: bytes, cause: type[ValueError]) -> None:
        [error] = ConsistentState.from_saved_bytes(data).unwrap_err()

        assert isinstance(error, machine_errors.SessionStateUnreadable)
        assert isinstance(error.cause, cause)

    def test_from_json__restores_typed_task_and_work_unit_variables_without_an_artifact(self) -> None:
        amount = Decimal("12.3400")
        price = VariableValue.from_builtin(DecimalType, amount)
        task = make.task().replace(variables={VariableName("price"): price})
        unit = make.work_unit(variables=make.variables(label="12.3400", message="  fix this\r\n"))
        state = make.mutable_state(tasks=[task], work_units=[unit]).freeze()

        payload = state.to_json()
        restored = ConsistentState.from_json(payload)

        assert json.loads(payload)["tasks"][0]["variables"] == {"price": {"type": "decimal", "value": "12.3400"}}
        [(name, saved)] = restored.tasks[0].variables.items()
        assert isinstance(name, VariableName)
        assert name == "price"
        assert saved.type.name == DecimalType.name
        assert isinstance(saved.value, Decimal)
        assert saved.value.as_tuple() == amount.as_tuple()
        local = restored.mutator().work_units[0].visit.variables
        assert local[VariableName("label")].type.name == StringType.name
        assert native_values(local) == {"label": "12.3400", "message": "  fix this\r\n"}


class TestMutableState:
    def test_build__creates_empty_not_started_state(self) -> None:
        state = MutableState.build()

        assert state.tasks == []
        assert state.work_units == []
        assert state.action_requests == []
        assert not state.started
        assert state.last_id == 0

    def test_next_ids__return_typed_ids_from_one_counter(self) -> None:
        state = MutableState.build()

        task_id = state.next_task_id()
        unit_id = state.next_work_unit_id()
        request_id = state.next_action_request_id()

        assert isinstance(task_id, TaskId)
        assert isinstance(unit_id, WorkUnitId)
        assert isinstance(request_id, ActionRequestId)
        assert (task_id.number, unit_id.number, request_id.number) == (1, 2, 3)
        assert state.last_id == 3

    def test_freeze_and_mutator__deep_copy_state(self) -> None:
        state = make.mutable_state(tasks=[make.task()])

        frozen = state.freeze()
        state.apply_changes(
            [ChangeSetTaskVariable(task_id=make.TASK_ID, name=VariableName("changed"), value=make.variable(1))]
        )
        mutable = frozen.mutator()
        mutable.apply_changes(
            [ChangeSetTaskVariable(task_id=make.TASK_ID, name=VariableName("mutable"), value=make.variable(2))]
        )

        assert frozen.tasks[0].variables == {}
        assert native_values(mutable.tasks[0].variables) == {"mutable": 2}

    def test_add_action_request__assigns_id_and_logs_request(self) -> None:
        state = make.mutable_state(last_id=2)
        request = make.action_request(id=None)
        machine_context = MachineServices(state=state.freeze())

        with services_scope(machine_context):
            state.add_action_request(request)

        assert state.action_requests == [request.replace(id=make.ACTION_REQUEST_ID)]
        assert [
            cell.model_dump(include={"message", "actor_id"}) for cell in machine_context.output.journal_records
        ] == [{"message": "Request agent action `Action title`", "actor_id": "donna"}]

    def test_apply_changes__applies_changes_in_order(self) -> None:
        state = make.mutable_state(tasks=[make.task()])

        name = VariableName("count")
        state.apply_changes(
            [ChangeSetTaskVariable(task_id=make.TASK_ID, name=name, value=make.variable(value)) for value in (1, 2)]
        )

        assert native_values(state.tasks[0].variables) == {"count": 2}

    @pytest.fixture
    def completion_context(self) -> MachineServices:
        primary = make.artifact_section(
            primary=True, meta=WorkflowMeta(vars={VariableName("result"): make.string_config()})
        )
        source = make.artifact_section(
            id=SectionId("ask"),
            meta=OperationMeta(allowed_transitions=make.goto_transitions(make.SECONDARY_SECTION_ID)),
        )
        destination = make.artifact_section(
            id=make.SECONDARY_SECTION_ID,
            meta=OperationMeta(
                allowed_transitions=[],
                inputs=[VariableName("result"), VariableName("attempt")],
                vars={
                    VariableName("attempt"): VariableConfig.model_validate({"type": "integer", "default": 0}),
                    VariableName("label"): make.string_config(default="private"),
                },
            ),
        )
        return MachineServices(artifact=make.artifact([primary, source, destination]))

    @pytest.fixture
    def pending(self) -> ActionRequest:
        return make.action_request(operation_id=artifact_section_id(make.ARTIFACT_ID, "ask"))

    def test_complete_action_request__queues_next_work_unit_and_removes_request(
        self, completion_context: MachineServices, pending: ActionRequest
    ) -> None:
        task = make.task().replace(variables=make.variables(result=""))
        state = make.mutable_state(tasks=[task], action_requests=[pending], last_id=2)

        with services_scope(completion_context):
            result = state.complete_action_request(make.ACTION_REQUEST_ID, make.SECONDARY_OPERATION_ID, {})

        assert result.unwrap() == task.id
        assert state.action_requests == []
        assert len(state.work_units) == 1
        assert state.work_units[0].id == "WU-3-d"
        assert state.work_units[0].visit.task_id == task.id
        assert state.work_units[0].visit.operation_id == make.SECONDARY_OPERATION_ID
        assert state.work_units[0].visit.variables == make.variables(attempt=0, label="private")
        assert task.variables == make.variables(result="")
        assert [
            cell.model_dump(include={"message", "actor_id"}) for cell in completion_context.output.journal_records
        ] == [{"message": "Complete agent action `Action title`", "actor_id": "human"}]

    def test_complete_action_request__queues_and_journals_for_the_suspended_owner(
        self, completion_context: MachineServices, pending: ActionRequest
    ) -> None:
        parent = make.task()
        child = make.task(id=TaskId("T-4-e"))
        child_request = pending.replace(id=ActionRequestId("AR-5-f"), task_id=child.id)
        state = make.mutable_state(tasks=[parent, child], action_requests=[pending, child_request], last_id=5)
        inputs = {VariableName("result"): " a=b ", VariableName("attempt"): " +0002 "}
        outer = ExecutionContext(
            current_task_id=child.id,
            current_work_unit_id=make.WORK_UNIT_ID,
            current_operation_id=make.PRIMARY_OPERATION_ID,
        )

        with services_scope(completion_context), execution_context.scope(outer):
            result = state.complete_action_request(make.ACTION_REQUEST_ID, make.SECONDARY_OPERATION_ID, inputs)
            assert execution_context.get() == outer

        assert result.unwrap() == parent.id
        assert state.current_task == child
        assert state.tasks[0].variables == make.variables(result=" a=b ")
        assert state.tasks[1].variables == {}
        assert state.action_requests == [child_request]
        [unit] = state.work_units
        assert unit.visit.task_id == parent.id
        assert unit.visit.operation_id == make.SECONDARY_OPERATION_ID
        assert unit.visit.variables == make.variables(attempt=2, label="private")
        [record] = completion_context.output.journal_records
        assert record.current_task_id == parent.id
        assert record.current_work_unit_id == outer.current_work_unit_id
        assert record.current_operation_id == outer.current_operation_id

    def test_complete_action_request__active_value_cannot_satisfy_suspended_input(
        self, completion_context: MachineServices, pending: ActionRequest
    ) -> None:
        child = make.task(id=TaskId("T-4-e")).replace(variables=make.variables(result="child"))
        state = make.mutable_state(tasks=[make.task(), child], action_requests=[pending], last_id=4)
        before = state.freeze()

        with services_scope(completion_context):
            result = state.complete_action_request(make.ACTION_REQUEST_ID, make.SECONDARY_OPERATION_ID, {})

        [error] = result.unwrap_err()
        assert isinstance(error, machine_errors.MissingOperationInput)
        assert error.variable_name == VariableName("result")
        assert error.variable_type == StringType.name
        assert state.freeze() == before
        assert completion_context.output.journal_records == []

    def test_complete_action_request__invalid_override_does_not_fall_back_to_default(
        self, completion_context: MachineServices, pending: ActionRequest
    ) -> None:
        state = make.mutable_state(tasks=[make.task()], action_requests=[pending])
        before = state.freeze()
        inputs = {VariableName("result"): "changed", VariableName("attempt"): "bad"}

        with services_scope(completion_context):
            result = state.complete_action_request(make.ACTION_REQUEST_ID, make.SECONDARY_OPERATION_ID, inputs)

        [error] = result.unwrap_err()
        assert isinstance(error, machine_errors.InvalidOperationInputValue)
        assert error.variable_name == VariableName("attempt")
        assert error.variable_type == IntegerType.name
        assert error.expected
        assert state.freeze() == before
        assert completion_context.output.journal_records == []

    @pytest.mark.usefixtures("default_workspace_config")
    def test_start_workflow__journals_and_creates_task_and_initial_work_unit(self) -> None:
        state = MutableState.build()
        primary = make.artifact_section(primary=True, meta=WorkflowMeta())
        machine_context = MachineServices(artifact=make.artifact([primary]), state=state.freeze())

        with services_scope(machine_context):
            state.start_workflow(make.PRIMARY_OPERATION_ID, {}, return_to=ReturnToCli()).unwrap()

        assert state.started
        [task] = state.tasks
        assert task.id == make.TASK_ID
        assert task.workflow_id == make.PRIMARY_OPERATION_ID
        assert isinstance(task.return_to, ReturnToCli)
        [unit] = state.work_units
        assert unit.id == make.WORK_UNIT_ID
        assert unit.visit.task_id == task.id
        assert unit.visit.operation_id == make.PRIMARY_OPERATION_ID
        assert unit.visit.variables == {}
        assert [
            cell.model_dump(include={"message", "actor_id"}) for cell in machine_context.output.journal_records
        ] == [{"message": "Start workflow `Workflow`", "actor_id": "human"}]

    @pytest.mark.parametrize("limit", [1, 2])
    def test_start_workflow__rejects_starts_at_or_above_the_limit_before_any_side_effects(self, limit: int) -> None:
        state = make.mutable_state(tasks=[make.task(), make.task(id=TaskId("T-2-c"))], last_id=2)
        before = state.freeze()
        primary = make.artifact_section(primary=True, meta=WorkflowMeta())
        services = MachineServices(artifact=make.artifact([primary]), state=before)
        config = workspace_config.Config(version=2, max_workflow_depth=WorkflowDepth(limit))

        with services_scope(services), workspace_config.config.scope(config):
            [error] = state.start_workflow(make.PRIMARY_OPERATION_ID, {}, return_to=ReturnToCli()).unwrap_err()

        assert isinstance(error, machine_errors.WorkflowDepthExceeded)
        assert error.workflow_id == make.PRIMARY_OPERATION_ID
        assert error.attempted_depth == 3
        assert error.max_workflow_depth == limit
        assert state.freeze() == before
        assert services.output.journal_records == []

    @pytest.mark.usefixtures("default_workspace_config")
    @pytest.mark.parametrize(
        ("operations", "expected_error"),
        [
            (
                [],
                machine_errors.ArtifactSectionNotFound(
                    artifact_id=make.ARTIFACT_ID, section_id=make.PRIMARY_SECTION_ID
                ),
            ),
            (
                [make.artifact_section(meta=OperationMeta(allowed_transitions=[]))],
                machine_errors.WorkflowSectionNotWorkflow(
                    artifact_id=make.ARTIFACT_ID, section_id=make.PRIMARY_SECTION_ID
                ),
            ),
        ],
        ids=["missing", "now-an-operation"],
    )
    def test_start_workflow__changed_primary_id_leaves_state_and_journal_unchanged(
        self, operations: list[ArtifactSection], expected_error: machine_errors.ArtifactValidationError
    ) -> None:
        state = MutableState.build()
        primary = make.artifact_section(id=make.SECONDARY_SECTION_ID, primary=True, meta=WorkflowMeta())
        machine_context = MachineServices(artifact=make.artifact([primary, *operations]), state=state.freeze())

        with services_scope(machine_context):
            [error] = state.start_workflow(make.PRIMARY_OPERATION_ID, {}, return_to=ReturnToCli()).unwrap_err()

        assert error == expected_error
        assert state == MutableState.build()
        assert machine_context.output.journal_records == []

    def test_finish_workflow__removes_task_and_logs_workflow_title(self) -> None:
        task = make.task()
        state = make.mutable_state(tasks=[task])
        workflow = make.artifact_section(primary=True, meta=WorkflowMeta())
        machine_context = MachineServices(artifact=make.artifact([workflow]), state=state.freeze())

        with services_scope(machine_context):
            state.finish_workflow(task.id)

        assert state.tasks == []
        assert machine_context.output.cells == []
        assert [
            cell.model_dump(include={"message", "actor_id"}) for cell in machine_context.output.journal_records
        ] == [{"message": "Finish workflow `Workflow`", "actor_id": "human"}]

    def test_finish_workflow__returns_only_the_finishing_tasks_outputs_in_contract_order(self) -> None:
        x, y, z = VariableName("x"), VariableName("y"), VariableName("z")
        meta = WorkflowMeta(
            vars={
                x: make.string_config(default="original"),
                y: VariableConfig.model_validate({"type": "integer"}),
                z: make.string_config(),
            },
            outputs=[y, x],
        )
        workflow = make.artifact_section(primary=True, meta=meta)
        parent = make.task().replace(variables=make.variables(x="parent", y=1))
        child = make.task(id=TaskId("T-2-c")).replace(variables=make.variables(x="", z="private", y=0))
        state = make.mutable_state(tasks=[parent, child])
        services = MachineServices(artifact=make.artifact([workflow]), state=state.freeze())

        with services_scope(services):
            state.finish_workflow(child.id)

        assert state.tasks == [parent]
        [result] = services.output.cells
        assert isinstance(result, WorkflowResultCell)
        assert list(result.outputs) == [y, x]
        assert result.outputs == make.variables(y=0, x="")

    @pytest.mark.usefixtures("default_workspace_config")
    def test_execute_next_work_unit__resumes_from_the_childs_saved_call_after_reload(
        self, mocker: MockerFixture
    ) -> None:
        parent = make.task().replace(variables=make.variables(x="parent"))
        unit = make.work_unit(
            operation_id=artifact_section_id(make.ARTIFACT_ID, "call"), variables=make.variables(label="saved")
        )
        state = make.mutable_state(tasks=[parent], work_units=[unit], last_id=2)
        services = MachineServices(
            artifact=make.recursive_workflow(), primitive=_StateOperation(), state=state.freeze()
        )
        target = ReturnToCaller(
            caller=unit.visit,
            outputs_from={VariableName("x"): VariableName("x")},
            next_operation_id=OperationCall.model_validate({"id": "next", "inputs_from": {"copy": "label"}}),
        )
        change = ChangeStartWorkflow(primary_section_id=make.PRIMARY_OPERATION_ID, inputs={}, return_to=target)
        execute = mocker.patch.object(_StateOperation, "execute_section", return_value=Ok([change]))

        with services_scope(services):
            state.execute_next_work_unit().unwrap()
            restored = ConsistentState.from_json(state.freeze().to_json()).mutator()
            waiting, child = restored.tasks
            assert waiting == parent
            assert child.return_to == target
            [entry] = restored.work_units
            assert entry.visit.task_id == child.id
            assert entry.visit.operation_id == make.PRIMARY_OPERATION_ID
            execute.return_value = Ok([ChangeFinishTask(task_id=child.id)])
            restored.execute_next_work_unit().unwrap()

        [resumed] = restored.tasks
        assert resumed.id == parent.id
        assert resumed.variables == make.variables(x="child")
        [queued] = restored.work_units
        assert queued.visit.task_id == parent.id
        assert queued.visit.operation_id == make.SECONDARY_OPERATION_ID
        assert queued.visit.variables == make.variables(copy="saved")
        assert services.output.cells == []

    def test_finish_workflow__failed_transition_preserves_the_child_and_all_caller_values(self) -> None:
        parent = make.task().replace(variables=make.variables(x="parent"))
        unit = make.work_unit(operation_id=artifact_section_id(make.ARTIFACT_ID, "call"))
        target = ReturnToCaller(
            caller=unit.visit,
            outputs_from={VariableName("x"): VariableName("x")},
            next_operation_id=OperationCall.model_validate({"id": "next", "inputs_from": {"copy": "pending"}}),
        )
        child = make.task(id=TaskId("T-3-d")).replace(variables=make.variables(x="child"), return_to=target)
        finish = make.work_unit(id=WorkUnitId("WU-4-e"), task_id=child.id, operation_id=make.SECONDARY_OPERATION_ID)
        state = make.mutable_state(tasks=[parent, child], work_units=[finish], last_id=4)
        before = state.freeze()
        services = MachineServices(artifact=make.recursive_workflow(), state=before)

        @unwrap_to_error
        def finish_child() -> Result[None]:
            state.finish_workflow(child.id)
            return Ok(None)

        with services_scope(services):
            [error] = finish_child().unwrap_err()

        assert isinstance(error, machine_errors.UnassignedTransitionSource)
        assert error.input_name == "copy"
        assert error.variable_name == "pending"
        assert state.freeze() == before
        assert services.output.cells == services.output.journal_records == []

    @pytest.mark.parametrize(
        "return_to",
        [
            ReturnToCli(),
            ReturnToCaller(
                caller=make.work_unit(operation_id=artifact_section_id(make.ARTIFACT_ID, "call")).visit,
                outputs_from={},
                next_operation_id=OperationCall(id=make.SECONDARY_SECTION_ID, inputs_from={}),
            ),
        ],
    )
    def test_finish_workflow__invalid_output_keeps_task_and_emits_nothing(self, return_to: WorkflowReturn) -> None:
        x, y = VariableName("x"), VariableName("y")
        meta = WorkflowMeta(vars={x: make.string_config(), y: make.string_config()}, outputs=[x, y])
        workflow = make.artifact_section(primary=True, meta=meta)
        task = make.task(id=TaskId("T-3-d")).replace(variables=make.variables(x="ready", y=1), return_to=return_to)
        state = make.mutable_state(tasks=[make.task(), task])
        before = state.freeze()
        services = MachineServices(artifact=make.artifact([workflow]), state=before)

        @unwrap_to_error
        def finish() -> Result[None]:
            state.finish_workflow(task.id)
            return Ok(None)

        with services_scope(services):
            [error] = finish().unwrap_err()

        assert isinstance(error, machine_errors.WorkflowOutputTypeMismatch)
        assert state.freeze() == before
        assert services.output.cells == []
        assert services.output.journal_records == []

    def test_execute_next_work_unit__applies_operation_changes_and_removes_unit(self) -> None:
        task = make.task()
        unit = make.work_unit()
        state = make.mutable_state(tasks=[task], work_units=[unit])
        machine_context = MachineServices(artifact=make.artifact(), primitive=_StateOperation(), state=state.freeze())
        outer = ExecutionContext(
            current_task_id=TaskId("T-8-i"),
            current_work_unit_id=WorkUnitId("WU-9-j"),
            current_operation_id=make.SECONDARY_OPERATION_ID,
        )

        with services_scope(machine_context):
            with execution_context.scope(outer):
                result = state.execute_next_work_unit()
                assert execution_context.get() == outer

        assert result.is_ok()
        assert state.work_units == []
        assert native_values(state.tasks[0].variables) == {
            "execution": ExecutionContext(
                current_task_id=task.id, current_work_unit_id=unit.id, current_operation_id=unit.visit.operation_id
            ).to_json()
        }
        assert not execution_context.is_set()

    @pytest.mark.usefixtures("default_workspace_config")
    def test_execute_next_work_unit__retains_the_executing_task_until_all_changes_are_applied(
        self, mocker: MockerFixture
    ) -> None:
        parent = make.task()
        child = make.task(id=TaskId("T-3-d"))
        unit = make.work_unit(task_id=child.id)
        state = make.mutable_state(tasks=[parent, child], work_units=[unit], last_id=3)
        primary = make.artifact_section(primary=True, meta=WorkflowMeta())
        services = MachineServices(
            artifact=make.artifact([primary]), primitive=_StateOperation(), state=state.freeze()
        )
        changes = [
            ChangeFinishTask(task_id=child.id),
            ChangeStartWorkflow(primary_section_id=child.workflow_id, inputs={}, return_to=ReturnToCli()),
        ]
        mocker.patch.object(_StateOperation, "execute_section", return_value=Ok(changes))

        with services_scope(services):
            state.execute_next_work_unit().unwrap()

        assert state.current_task != child
        execution, finish, start = services.output.journal_records
        assert execution.current_task_id == finish.current_task_id == start.current_task_id == child.id
        assert finish.current_work_unit_id is None
        assert start.current_work_unit_id is None

    @pytest.mark.parametrize("unexpected", [False, True])
    def test_execute_next_work_unit__restores_scopes_after_failure(
        self, mocker: MockerFixture, unexpected: bool
    ) -> None:
        task = make.task()
        unit = make.work_unit()
        state = make.mutable_state(tasks=[task], work_units=[unit])
        machine_context = MachineServices(artifact=make.artifact(), primitive=_StateOperation(), state=state.freeze())
        failure = EnvironmentError(code="unavailable", message="Unavailable")
        execute = mocker.patch.object(_StateOperation, "execute_section", return_value=Err([failure]))
        if unexpected:
            execute.side_effect = ValueError("unexpected defect")
        outer = ExecutionContext(
            current_work_unit_id=WorkUnitId("WU-9-j"), current_operation_id=make.SECONDARY_OPERATION_ID
        )

        with services_scope(machine_context):
            with execution_context.scope(outer):
                if unexpected:
                    with pytest.raises(ValueError):
                        state.execute_next_work_unit()
                else:
                    assert state.execute_next_work_unit().unwrap_err() == [failure]
                assert execution_context.get() == outer

        assert state.work_units == [unit]
        assert state.tasks[0].variables == {}
        assert not execution_context.is_set()


def _queued_state(*, awaiting_retry: bool = False) -> ConsistentState:
    state = make.mutable_state(tasks=[make.task()], work_units=[make.work_unit()], last_id=2)
    if awaiting_retry:
        state.apply_changes([ChangeMarkWorkUnitAwaitingRetry(work_unit_id=make.WORK_UNIT_ID)])
    return state.freeze()


class TestRecordFailure:
    def test_reports_both_the_execution_error_and_the_failure_to_save_the_retry(self, mocker: MockerFixture) -> None:
        state = _queued_state()
        services = MachineServices(state=state)
        failure = JournalCommandFailed(command=["journal"], returncode=1, details="unavailable")
        conflict = machine_errors.SessionStateChangedExternally()
        mocker.patch.object(services.state, "save", return_value=Err([conflict]))

        with services_scope(services):
            result = _record_failure(state, state.work_units[0], [failure])

        assert result.unwrap_err() == [failure, conflict]
        assert services.state.state == state

    def test_repeated_failure_keeps_the_saved_marker_without_another_write(self) -> None:
        state = _queued_state(awaiting_retry=True)
        services = MachineServices(state=state)
        failure = JournalCommandFailed(command=["journal"], returncode=1, details="unavailable")

        with services_scope(services):
            result = _record_failure(state, state.work_units[0], [failure])

        assert result.unwrap_err() == [failure]
        assert services.state.saved == []


class TestRunWorkUnits:
    def test_saves_each_completed_visit_before_advancing_to_the_next(self) -> None:
        first = make.work_unit()
        second = make.work_unit(id=WorkUnitId("WU-3-d"))
        state = make.mutable_state(tasks=[make.task()], work_units=[first, second], last_id=3).freeze()
        services = MachineServices(artifact=make.artifact(), primitive=_StateOperation(), state=state)

        with services_scope(services):
            run_work_units(state).unwrap()

        assert [unit for _, _, unit in services.artifacts.executed] == [first, second]
        assert [saved.work_units for saved in services.state.saved] == [[second], []]

    def test_save_failure_stops_execution_before_the_next_visit(self, mocker: MockerFixture) -> None:
        first = make.work_unit()
        second = make.work_unit(id=WorkUnitId("WU-3-d"))
        state = make.mutable_state(tasks=[make.task()], work_units=[first, second], last_id=3).freeze()
        services = MachineServices(artifact=make.artifact(), primitive=_StateOperation(), state=state)
        conflict = machine_errors.SessionStateChangedExternally()
        save = mocker.patch.object(services.state, "save", return_value=Err([conflict]))

        with services_scope(services):
            result = run_work_units(state)

        assert result.unwrap_err() == [conflict]
        assert [unit for _, _, unit in services.artifacts.executed] == [first]
        save.assert_called_once()
        assert save.call_args.args[0].work_units == [second]

    def test_waits_for_an_explicit_retry_before_running_the_failed_visit(self) -> None:
        state = _queued_state(awaiting_retry=True)
        services = MachineServices(artifact=make.artifact(), primitive=_StateOperation(), state=state)

        with services_scope(services):
            run_work_units(state).unwrap()
            assert services.artifacts.executed == []
            assert services.state.saved == []

            run_work_units(state, retry_first=True).unwrap()

        [(_, _, retried)] = services.artifacts.executed
        assert retried == state.work_units[0]
        [saved] = services.state.saved
        assert saved.work_units == []

    def test_failure_while_applying_changes_marks_the_last_saved_visit_without_partial_changes(
        self, mocker: MockerFixture
    ) -> None:
        state = _queued_state()
        services = MachineServices(artifact=make.artifact(), primitive=_StateOperation(), state=state)
        request = ChangeAddActionRequest(action_request=make.action_request(id=None))
        mocker.patch.object(_StateOperation, "execute_section", return_value=Ok([request]))
        failure = JournalCommandFailed(command=["journal"], returncode=1, details="unavailable")
        # The request allocates its ID before writing the second journal event.
        mocker.patch.object(services.output, "journal", side_effect=[Ok(None), Err([failure])])

        with services_scope(services):
            result = run_work_units(state)

        assert result.unwrap_err() == [failure]
        [saved] = services.state.saved
        assert saved == state.replace(work_units=[state.work_units[0].replace(awaiting_retry=True)])

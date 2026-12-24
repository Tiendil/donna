import pytest
from llm_tool_cli.core.errors import EnvironmentError
from llm_tool_cli.core.result import Err, Ok, Result
from llm_tool_cli.output.errors import JournalCommandFailed
from llm_tool_cli.protocol import Protocol
from pytest_mock import MockerFixture

from donna.domain.artifact_ids import ArtifactId, ArtifactSectionId
from donna.domain.id_paths import NormalizedRawIdPath
from donna.domain.ids import SectionId, VariableName
from donna.domain.internal_ids import ActionRequestId, TaskId, WorkUnitId
from donna.domain.python_path import PythonPath
from donna.machine import errors as machine_errors
from donna.machine.action_requests import ActionRequest
from donna.machine.artifacts import Artifact, ArtifactSection
from donna.machine.changes import Change, ChangeAddActionRequest
from donna.machine.context import ExecutionContext, execution_context
from donna.machine.operations import OperationMeta, WorkflowMeta
from donna.machine.primitives import Primitive
from donna.machine.state import ConsistentState, MutableState
from donna.machine.tasks import OperationVisit, ReturnToCli, Task, WorkUnit
from donna.machine.tests import make as machine_make
from donna.primitives.sections import FinishWorkflow
from donna.runtime import sessions
from donna.runtime.tests import make
from donna.workspaces.tests.fixtures import default_workspace_config

__all__ = ["default_workspace_config"]

ARTIFACT_ID = ArtifactId("@/workflows/runtime.donna.md")
START_SECTION_ID = SectionId("start")
NEXT_SECTION_ID = SectionId("next")
OTHER_SECTION_ID = SectionId("other")
START_OPERATION_ID = ArtifactSectionId("@/workflows/runtime.donna.md:start")
NEXT_OPERATION_ID = ArtifactSectionId("@/workflows/runtime.donna.md:next")
OTHER_OPERATION_ID = ArtifactSectionId("@/workflows/runtime.donna.md:other")
DISALLOWED_DESTINATIONS = [OTHER_OPERATION_ID, ArtifactSectionId("@/workflows/other.donna.md:next")]
OPERATION_KIND = PythonPath(NormalizedRawIdPath("donna.runtime.tests.test_sessions.operation"))
TASK_ID = TaskId("T-1-b")
WORK_UNIT_ID = WorkUnitId("WU-2-c")
ACTION_REQUEST_ID = ActionRequestId("AR-3-d")


class _NoopOperation(Primitive):
    def execute_section(
        self,
        task: Task,
        unit: WorkUnit,
        artifact: Artifact,
        section_id: SectionId,
    ) -> Result[list[Change]]:
        return Ok([])


class _RequestActionOperation(Primitive):
    def execute_section(
        self,
        task: Task,
        unit: WorkUnit,
        artifact: Artifact,
        section_id: SectionId,
    ) -> Result[list[Change]]:
        request = ActionRequest.build(
            title="Choose next",
            request="Pick the next operation",
            operation_id=START_OPERATION_ID,
            task_id=task.id,
        )
        return Ok([ChangeAddActionRequest(action_request=request)])


def _operation_section(
    *,
    id: SectionId,
    primary: bool = False,
    destinations: list[SectionId] | None = None,
) -> ArtifactSection:
    return machine_make.artifact_section(
        id=id,
        artifact_id=ARTIFACT_ID,
        kind=OPERATION_KIND,
        title=f"Operation {id}",
        description=f"Description for {id}",
        primary=primary,
        meta=OperationMeta(allowed_transitions=machine_make.goto_transitions(*(destinations or []))),
    )


def _artifact() -> Artifact:
    return Artifact(
        id=ARTIFACT_ID,
        sections=[
            _operation_section(id=START_SECTION_ID, primary=True, destinations=[NEXT_SECTION_ID]),
            _operation_section(id=NEXT_SECTION_ID),
            _operation_section(id=OTHER_SECTION_ID),
        ],
    )


def _context(
    *,
    state: ConsistentState | None = None,
    primitive: Primitive | None = None,
) -> make.RuntimeServices:
    return make.RuntimeServices(
        state=state or MutableState.build().freeze(),
        artifact=_artifact(),
        primitive=primitive or _NoopOperation(),
    )


def _task() -> Task:
    return Task.build(id=TASK_ID, workflow_id=START_OPERATION_ID, return_to=ReturnToCli())


def _work_unit(id: WorkUnitId, task_id: TaskId, operation_id: ArtifactSectionId) -> WorkUnit:
    visit = OperationVisit(task_id=task_id, operation_id=operation_id, variables={})
    return WorkUnit.build(id=id, visit=visit)


def _action_request(operation_id: ArtifactSectionId = START_OPERATION_ID) -> ActionRequest:
    return ActionRequest(
        id=ACTION_REQUEST_ID,
        task_id=TASK_ID,
        title="Choose next",
        request="Pick next",
        operation_id=operation_id,
    )


class TestLoadState:
    def test_returns_loaded_state(self) -> None:
        state = MutableState.build().freeze()
        runtime_context = _context(state=state)

        with make.services_scope(runtime_context):
            result = sessions.load_state()

        assert result.is_ok()
        assert result.unwrap() == state
        assert runtime_context.state.saved == []

    def test_rejects_an_invalid_pending_request_without_replacing_the_session(self) -> None:
        state = MutableState(
            tasks=[_task()],
            work_units=[],
            action_requests=[_action_request(NEXT_OPERATION_ID)],
            started=True,
            last_id=3,
        ).freeze()
        services = _context(state=state)

        with make.services_scope(services):
            [error] = sessions.load_state().unwrap_err()

        assert isinstance(error, machine_errors.NoActionDestinations)
        assert error.artifact_id == ARTIFACT_ID
        assert error.section_id == NEXT_SECTION_ID
        assert any(ACTION_REQUEST_ID in scope for scope in error.scope)
        assert services.state.saved == []

    @pytest.mark.parametrize("save", [False, True])
    def test_creates_empty_state_when_session_state_is_missing(self, save: bool) -> None:
        runtime_context = _context()
        runtime_context.state.state = None
        runtime_context.state.errors = [machine_errors.SessionStateNotInitialized()]

        with make.services_scope(runtime_context):
            result = sessions.load_state(save_if_missing=save)

        assert result.is_ok()
        loaded_state = result.unwrap()
        assert loaded_state == MutableState.build().freeze()
        assert runtime_context.state.saved == ([loaded_state] if save else [])

    @pytest.mark.parametrize("mixed", [False, True])
    def test_returns_non_initialization_errors_without_saving(self, mixed: bool) -> None:
        error = machine_errors.SessionStateChangedExternally()
        errors: list[EnvironmentError] = [machine_errors.SessionStateNotInitialized(), error] if mixed else [error]
        runtime_context = _context()
        runtime_context.state.errors = errors.copy()

        with make.services_scope(runtime_context):
            result = sessions.load_state()

        assert result.is_err()
        assert result.unwrap_err() == errors
        assert runtime_context.state.saved == []


class TestActiveTaskScope:
    @pytest.mark.parametrize(
        ("has_task", "error"),
        [
            (True, None),
            (False, None),
            (False, machine_errors.SessionStateNotInitialized()),
            (False, machine_errors.SessionStateChangedExternally()),
        ],
    )
    def test_scopes_only_the_saved_task_without_creating_state(
        self, has_task: bool, error: EnvironmentError | None
    ) -> None:
        state = MutableState.build()
        if has_task:
            state.add_task(_task())
        services = _context(state=state.freeze())
        if error is not None:
            services.state.errors = [error]
        outer = ExecutionContext(
            current_task_id=TaskId("T-4-e"),
            current_work_unit_id=WORK_UNIT_ID,
            current_operation_id=START_OPERATION_ID,
        )

        with make.services_scope(services), execution_context.scope(outer):
            with sessions.active_task_scope():
                assert execution_context.get() == outer.replace(current_task_id=TASK_ID if has_task else None)
            assert execution_context.get() == outer

        assert services.state.loaded_count == 1
        assert services.state.saved == []

    def test_supplied_snapshot_needs_no_additional_load(self) -> None:
        state = MutableState.build()
        state.add_task(_task())
        saved = state.freeze()
        services = _context(state=saved)

        with make.services_scope(services), sessions.active_task_scope(saved):
            assert execution_context.get().current_task_id == TASK_ID

        assert services.state.loaded_count == 0

    def test_unexpected_session_failure_propagates(self, mocker: MockerFixture) -> None:
        services = _context()
        mocker.patch.object(services.state, "load", side_effect=ValueError("unexpected defect"))
        with make.services_scope(services), pytest.raises(ValueError, match="unexpected defect"):
            with sessions.active_task_scope():
                pytest.fail("A failed load must propagate before entering the scope")


class TestNewSession:
    def test_creates_fresh_state_and_reports_success(self) -> None:
        existing_state = MutableState.build()
        existing_state.mark_started()
        existing_state.add_task(_task())
        runtime_context = _context(state=existing_state.freeze())

        outer = ExecutionContext(current_task_id=TASK_ID)
        with make.services_scope(runtime_context), execution_context.scope(outer):
            result = sessions.new_session()
            assert execution_context.get() == outer

        assert result.is_ok()
        assert runtime_context.state.loaded_count == 0
        assert runtime_context.state.saved == [MutableState.build().freeze()]
        assert runtime_context.output.journal_records[0].current_task_id is None
        assert [
            cell.model_dump(include={"message", "actor_id"}) for cell in runtime_context.output.journal_records
        ] == [{"message": "Created new session state.", "actor_id": "human"}]
        assert runtime_context.output.cells[0].render(Protocol.human)[0].kind == "operation_succeeded"


class TestClear:
    def test_resets_workspace_session_dir_and_reports_success(self, mocker: MockerFixture) -> None:
        reset_dir = mocker.patch("donna.runtime.sessions.workspace_sessions.reset_dir")

        runtime_context = _context()
        with make.services_scope(runtime_context):
            result = sessions.clear()

        assert result.is_ok()
        reset_dir.assert_called_once_with()
        assert runtime_context.output.cells[0].render(Protocol.human)[0].kind == "operation_succeeded"
        output = runtime_context.output.cells[0].render(Protocol.automation)[0]
        assert output.meta == {"type": "operation_succeeded"}
        assert output.content == "Cleared session."


class TestContinue:
    @pytest.fixture
    def retry_artifact(self) -> Artifact:
        primary = _operation_section(id=START_SECTION_ID, primary=True).replace(
            meta=WorkflowMeta(vars={VariableName("x"): machine_make.string_config()})
        )
        return Artifact(id=ARTIFACT_ID, sections=[primary])

    @pytest.fixture
    def failed_entry(self, retry_artifact: Artifact) -> make.RuntimeServices:
        state = MutableState.build()
        state.add_task(_task())
        state.add_work_unit(_work_unit(WORK_UNIT_ID, TASK_ID, START_OPERATION_ID).replace(awaiting_retry=True))
        return make.RuntimeServices(state=state.freeze(), artifact=retry_artifact, primitive=_NoopOperation())

    @pytest.mark.parametrize("assignments", [None, {VariableName("x"): "new"}])
    def test_missing_pending_operation_blocks_retry_before_saving_or_executing(
        self, retry_artifact: Artifact, assignments: dict[VariableName, str] | None
    ) -> None:
        child = _task().replace(id=TaskId("T-4-e"))
        failed = _work_unit(WorkUnitId("WU-5-f"), child.id, START_OPERATION_ID).replace(awaiting_retry=True)
        state = MutableState(
            tasks=[_task(), child],
            work_units=[failed],
            action_requests=[_action_request(NEXT_OPERATION_ID)],
            started=True,
            last_id=5,
        ).freeze()
        services = make.RuntimeServices(state=state, artifact=retry_artifact, primitive=_NoopOperation())

        with make.services_scope(services):
            result = sessions.continue_(assignments)

        [error] = result.unwrap_err()
        assert isinstance(error, machine_errors.ArtifactSectionNotFound)
        assert error.artifact_id == ARTIFACT_ID
        assert error.section_id == NEXT_SECTION_ID
        assert services.state.saved == []
        assert services.artifacts.executed == []
        assert services.output.journal_records == []

    def test_saves_accepted_assignments_before_running_the_current_visit(
        self, failed_entry: make.RuntimeServices
    ) -> None:
        name = VariableName("x")

        with make.services_scope(failed_entry):
            sessions.continue_({name: "new"}).unwrap()

        accepted, completed = failed_entry.state.saved
        assert accepted.tasks[0].variables[name].value == "new"
        assert accepted.work_units == [
            _work_unit(WORK_UNIT_ID, TASK_ID, START_OPERATION_ID).replace(awaiting_retry=True)
        ]
        assert failed_entry.artifacts.executed == [(ARTIFACT_ID, accepted.tasks[0], accepted.work_units[0])]
        assert completed.work_units == []

    def test_save_failure_prevents_execution(self, failed_entry: make.RuntimeServices, mocker: MockerFixture) -> None:
        conflict = machine_errors.SessionStateChangedExternally()
        mocker.patch.object(failed_entry.state, "save", return_value=Err([conflict]))

        with make.services_scope(failed_entry):
            result = sessions.continue_({VariableName("x"): "new"})

        assert result.unwrap_err() == [conflict]
        assert failed_entry.artifacts.executed == []
        assert failed_entry.output.journal_records == []

    @pytest.mark.parametrize("queued", [False, True])
    def test_rejects_assignments_when_only_a_suspended_workflow_failed(self, queued: bool) -> None:
        child = _task().replace(id=TaskId("T-3-d"))
        state = MutableState.build()
        state.add_task(_task())
        state.add_work_unit(_work_unit(WORK_UNIT_ID, TASK_ID, START_OPERATION_ID).replace(awaiting_retry=True))
        state.add_task(child)
        if queued:
            state.add_work_unit(_work_unit(WorkUnitId("WU-4-e"), child.id, START_OPERATION_ID))
        services = _context(state=state.freeze())

        with make.services_scope(services):
            result = sessions.continue_({VariableName("x"): "new"})

        assert result.unwrap_err() == [machine_errors.NoPendingRetry()]
        assert services.state.saved == []
        assert services.state.state == state.freeze()
        assert services.output.journal_records == []
        assert services.artifacts.executed == []

    def test_runs_queued_work_until_action_request_and_returns_details(self) -> None:
        state = MutableState(
            tasks=[_task()],
            work_units=[_work_unit(WORK_UNIT_ID, TASK_ID, START_OPERATION_ID)],
            action_requests=[],
            started=True,
            last_id=2,
        )
        runtime_context = _context(state=state.freeze(), primitive=_RequestActionOperation())

        with make.services_scope(runtime_context):
            result = sessions.continue_()

        assert result.is_ok()
        final_state = runtime_context.state.state
        assert final_state is not None
        assert final_state.work_units == []
        assert len(final_state.action_requests) == 1
        assert runtime_context.state.saved[-1] == final_state
        assert [cell.render(Protocol.human)[0].kind for cell in runtime_context.output.cells] == [
            "session_state_status",
            "action_request",
        ]


class TestStatus:
    def test_returns_current_state_info_cell(self) -> None:
        runtime_context = _context()

        with make.services_scope(runtime_context):
            result = sessions.status()

        assert result.is_ok()
        assert [cell.render(Protocol.human)[0].kind for cell in runtime_context.output.cells] == [
            "session_state_status"
        ]


class TestDetails:
    def test_returns_current_state_detail_cells(self) -> None:
        state = MutableState(
            tasks=[_task()],
            work_units=[],
            action_requests=[_action_request()],
            started=True,
            last_id=3,
        )
        runtime_context = _context(state=state.freeze())

        with make.services_scope(runtime_context):
            result = sessions.details()

        assert result.is_ok()
        assert [cell.render(Protocol.human)[0].kind for cell in runtime_context.output.cells] == [
            "session_state_status",
            "action_request",
        ]

    def test_emits_only_the_summary_without_saving_when_no_requests_are_pending(self) -> None:
        state = MutableState.build().freeze()
        services = _context(state=state)

        with make.services_scope(services):
            sessions.details().unwrap()

        assert services.output.cells == [state.status_cell()]
        assert services.state.saved == []

    def test_emits_nothing_when_a_later_request_fails(self) -> None:
        second = _action_request(NEXT_OPERATION_ID).replace(id=ActionRequestId("AR-4-e"))
        state = MutableState(
            tasks=[_task()], work_units=[], action_requests=[_action_request(), second], started=True, last_id=4
        )
        services = _context(state=state.freeze())

        with make.services_scope(services):
            result = sessions.details()

        [error] = result.unwrap_err()
        assert isinstance(error, machine_errors.NoActionDestinations)
        assert error.artifact_id == ARTIFACT_ID
        assert error.section_id == NEXT_SECTION_ID
        assert services.output.cells == []
        assert services.state.saved == []


@pytest.mark.usefixtures("default_workspace_config")
class TestStartWorkflow:
    @pytest.fixture
    def runtime_context(self) -> make.RuntimeServices:
        x = VariableName("x")
        meta = WorkflowMeta(vars={x: machine_make.string_config()}, inputs=[x])
        primary = _operation_section(id=SectionId("primary"), primary=True).replace(meta=meta)
        ask = _operation_section(id=START_SECTION_ID, destinations=[NEXT_SECTION_ID])
        return make.RuntimeServices(
            state=MutableState.build().freeze(),
            artifact=Artifact(id=ARTIFACT_ID, sections=[primary, ask, _operation_section(id=NEXT_SECTION_ID)]),
            primitive=_RequestActionOperation(),
        )

    def test_nested_start_uses_the_previous_task_until_the_new_task_runs(
        self, runtime_context: make.RuntimeServices
    ) -> None:
        with make.services_scope(runtime_context):
            sessions.start_workflow(ARTIFACT_ID, {VariableName("x"): "parent"}).unwrap()
            sessions.start_workflow(ARTIFACT_ID, {VariableName("x"): "child"}).unwrap()
            assert execution_context.get() == ExecutionContext()

        parent, child = runtime_context.state.saved[-1].tasks
        assert [event.current_task_id for event in runtime_context.output.journal_records] == [
            None,
            parent.id,
            parent.id,
            parent.id,
            child.id,
            child.id,
        ]

    def test_rejects_non_workflow_primary_before_session_access(self) -> None:
        runtime_context = _context()
        with make.services_scope(runtime_context):
            [error] = sessions.start_workflow(ARTIFACT_ID, {}).unwrap_err()

        assert isinstance(error, machine_errors.WorkflowSectionNotWorkflow)
        assert error.artifact_id == ARTIFACT_ID
        assert error.section_id == START_SECTION_ID
        assert runtime_context.state.loaded_count == 0
        assert runtime_context.state.saved == []
        assert runtime_context.output.journal_records == []
        assert runtime_context.artifacts.executed == []

    def test_rejects_missing_inputs_before_session_access_or_execution(
        self, runtime_context: make.RuntimeServices
    ) -> None:
        with make.services_scope(runtime_context):
            [error] = sessions.start_workflow(ARTIFACT_ID, {}).unwrap_err()

        assert isinstance(error, machine_errors.MissingWorkflowInput)
        assert error.variable_name == VariableName("x")
        assert runtime_context.state.loaded_count == 0
        assert runtime_context.state.saved == []
        assert runtime_context.output.journal_records == []
        assert runtime_context.artifacts.executed == []

    def test_start_journal_failure_prevents_saving_and_execution(
        self, runtime_context: make.RuntimeServices, mocker: MockerFixture
    ) -> None:
        failure = JournalCommandFailed(command=["journal"], returncode=1, details="unavailable")
        mocker.patch.object(runtime_context.output, "journal", return_value=Err([failure]))

        with make.services_scope(runtime_context):
            result = sessions.start_workflow(ARTIFACT_ID, {VariableName("x"): "value"})

        assert result.unwrap_err() == [failure]
        assert runtime_context.state.saved == []
        assert runtime_context.artifacts.executed == []

    def test_starts_primary_workflow_operation_runs_it_and_returns_details(
        self, runtime_context: make.RuntimeServices
    ) -> None:
        x = VariableName("x")
        with make.services_scope(runtime_context):
            result = sessions.start_workflow(ARTIFACT_ID, {x: "value"})

        assert result.is_ok()
        final_state = runtime_context.state.state
        assert final_state is not None
        assert final_state.started
        assert len(final_state.tasks) == 1
        assert final_state.tasks[0].variables[x].value == "value"
        assert final_state.work_units == []
        assert len(final_state.action_requests) == 1
        assert runtime_context.artifacts.loaded[0][0] == ARTIFACT_ID
        assert set(runtime_context.artifacts.viewed) == {ARTIFACT_ID}
        assert [cell.render(Protocol.human)[0].kind for cell in runtime_context.output.cells] == [
            "session_state_status",
            "action_request",
        ]


class TestCompleteActionRequest:
    def test_invalid_suspended_request_blocks_completion_before_saving_or_executing(self) -> None:
        child = _task().replace(id=TaskId("T-4-e"))
        selected = ActionRequestId("AR-5-f")
        active = _action_request().replace(id=selected, task_id=child.id)
        state = MutableState(
            tasks=[_task(), child],
            work_units=[],
            action_requests=[_action_request(OTHER_OPERATION_ID), active],
            started=True,
            last_id=5,
        ).freeze()
        services = _context(state=state)

        with make.services_scope(services):
            result = sessions.complete_action_request(selected, NEXT_OPERATION_ID, {})

        [error] = result.unwrap_err()
        assert isinstance(error, machine_errors.NoActionDestinations)
        assert error.artifact_id == ARTIFACT_ID
        assert error.section_id == OTHER_SECTION_ID
        assert services.state.saved == []
        assert services.artifacts.executed == []
        assert services.output.journal_records == []

    def test_journal_follows_the_finishing_child_then_the_resumed_parent(self) -> None:
        parent = _task().replace(workflow_id=OTHER_OPERATION_ID)
        child = parent.replace(id=TaskId("T-4-e"))
        parent_unit = _work_unit(WORK_UNIT_ID, TASK_ID, NEXT_OPERATION_ID)
        state = MutableState(
            tasks=[parent, child],
            work_units=[parent_unit],
            action_requests=[_action_request().replace(task_id=child.id)],
            started=True,
            last_id=4,
        )
        primary = _operation_section(id=OTHER_SECTION_ID, primary=True).replace(meta=WorkflowMeta())
        ask = _operation_section(id=START_SECTION_ID, destinations=[NEXT_SECTION_ID])
        services = make.RuntimeServices(
            state=state.freeze(),
            artifact=Artifact(id=ARTIFACT_ID, sections=[primary, ask, _operation_section(id=NEXT_SECTION_ID)]),
            primitive=FinishWorkflow(),
        )

        with make.services_scope(services):
            sessions.complete_action_request(ACTION_REQUEST_ID, NEXT_OPERATION_ID, {}).unwrap()
            assert execution_context.get() == ExecutionContext()

        child_unit = services.state.saved[0].work_units[1]
        assert [
            (event.current_task_id, event.current_work_unit_id, event.current_operation_id)
            for event in services.output.journal_records
        ] == [
            (child.id, None, None),
            (child.id, child_unit.id, NEXT_OPERATION_ID),
            (child.id, None, None),
            (parent.id, parent_unit.id, NEXT_OPERATION_ID),
            (parent.id, None, None),
        ]

    def test_saves_suspended_completion_without_executing_active_work(self) -> None:
        child = _task().replace(id=TaskId("T-4-e"))
        queued = _work_unit(WorkUnitId("WU-5-f"), child.id, START_OPERATION_ID)
        state = MutableState(
            tasks=[_task(), child], work_units=[queued], action_requests=[_action_request()], started=True, last_id=5
        )
        runtime_context = _context(state=state.freeze())

        with make.services_scope(runtime_context):
            sessions.complete_action_request(ACTION_REQUEST_ID, NEXT_OPERATION_ID, {}).unwrap()

        assert runtime_context.artifacts.executed == []
        [completion] = runtime_context.output.journal_records
        assert completion.current_task_id == TASK_ID
        [saved] = runtime_context.state.saved
        assert saved.action_requests == []
        active, deferred = saved.work_units
        assert active == queued
        assert deferred.visit.task_id == TASK_ID
        assert deferred.visit.operation_id == NEXT_OPERATION_ID

    def test_completes_request_runs_next_operation_and_returns_details(self) -> None:
        state = MutableState(
            tasks=[_task()],
            work_units=[],
            action_requests=[_action_request()],
            started=True,
            last_id=3,
        )
        runtime_context = _context(state=state.freeze())

        with make.services_scope(runtime_context):
            result = sessions.complete_action_request(ACTION_REQUEST_ID, NEXT_OPERATION_ID, {})

        assert result.is_ok()
        final_state = runtime_context.state.state
        assert final_state is not None
        assert final_state.action_requests == []
        assert final_state.work_units == []
        assert len(runtime_context.state.saved) == 2
        assert runtime_context.artifacts.executed[0][0] == ARTIFACT_ID
        assert [cell.render(Protocol.human)[0].kind for cell in runtime_context.output.cells] == [
            "session_state_status"
        ]

    @pytest.mark.parametrize("destination", DISALLOWED_DESTINATIONS)
    def test_returns_error_for_disallowed_transition_without_saving(self, destination: ArtifactSectionId) -> None:
        state = MutableState(
            tasks=[_task()],
            work_units=[],
            action_requests=[_action_request()],
            started=True,
            last_id=3,
        )
        runtime_context = _context(state=state.freeze())

        with make.services_scope(runtime_context):
            result = sessions.complete_action_request(ACTION_REQUEST_ID, destination, {})

        [error] = result.unwrap_err()
        assert isinstance(error, machine_errors.InvalidOperationTransition)
        assert error.operation_id == START_OPERATION_ID
        assert error.next_operation_id == destination
        assert runtime_context.state.saved == []

    def test_rejected_input_does_not_save_journal_or_execute(self) -> None:
        state = MutableState(
            tasks=[_task()], work_units=[], action_requests=[_action_request()], started=True, last_id=3
        )
        runtime_context = _context(state=state.freeze())
        name = VariableName("x")

        with make.services_scope(runtime_context):
            result = sessions.complete_action_request(ACTION_REQUEST_ID, NEXT_OPERATION_ID, {name: "value"})

        [error] = result.unwrap_err()
        assert isinstance(error, machine_errors.UnexpectedOperationInput)
        assert error.operation_id == NEXT_OPERATION_ID
        assert error.variable_name == name
        assert runtime_context.state.saved == []
        assert runtime_context.output.journal_records == []
        assert runtime_context.artifacts.executed == []

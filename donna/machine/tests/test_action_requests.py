from pathlib import Path

from llm_tool_cli.config.project import ProjectConfig, project_config
from llm_tool_cli.core.errors import EnvironmentError
from llm_tool_cli.core.result import Err, Ok, Result
from llm_tool_cli.paths import ProjectConfigPath
from llm_tool_cli.protocol.logic_cells.base import LogicCell

from donna.domain.artifact_ids import artifact_section_id
from donna.domain.id_paths import NormalizedRawIdPath
from donna.domain.ids import SectionId, VariableName
from donna.domain.internal_ids import ActionRequestId, TaskId
from donna.domain.python_path import PythonPath
from donna.domain.variable_types import DecimalType, IntegerType, StringType
from donna.machine.action_requests import ActionRequest, _describe_operation_inputs, validate_pending_requests
from donna.machine.artifacts import Artifact, VariableConfig
from donna.machine.errors import NoActionDestinations, SessionStateChangedExternally, UndeclaredOperationInput
from donna.machine.operations import OperationMeta, WorkflowMeta
from donna.machine.primitives import Primitive
from donna.machine.tasks import Task
from donna.machine.tests import make
from donna.machine.tests.helpers import MachineServices, services_scope
from donna.protocol import ActionInput, ActionRequestCell, ActionTransition, RenderedArtifactCell
from donna.runtime.tests.make import FakeStateStore

CONFIG_PATH = ProjectConfigPath(Path("/project/donna.toml"))


class _Review(Primitive):
    def supplementary_action_request_cells(
        self, task: Task, artifact: Artifact, section_id: SectionId, request_id: ActionRequestId
    ) -> Result[list[LogicCell]]:
        section = artifact.get_section(section_id).unwrap()
        return Ok(
            [
                RenderedArtifactCell(artifact_id=artifact.id, content=f"{task.id} / {request_id}"),
                RenderedArtifactCell(artifact_id=artifact.id, content=section.description),
            ]
        )


class _UnavailableReview(Primitive):
    def supplementary_action_request_cells(
        self, task: Task, artifact: Artifact, section_id: SectionId, request_id: ActionRequestId
    ) -> Result[list[LogicCell]]:
        return Err([EnvironmentError(code="review.unavailable", message="Review unavailable")])


class TestActionRequest:
    def test_build__creates_pending_request_without_id(self) -> None:
        request = ActionRequest.build(
            title="Need input",
            request="Choose next step",
            operation_id=make.PRIMARY_OPERATION_ID,
            task_id=make.TASK_ID,
        )

        assert request.id is None
        assert request.task_id == make.TASK_ID
        assert request.title == "Need input"
        assert request.request == "Choose next step"
        assert request.operation_id == make.PRIMARY_OPERATION_ID

    def test_to_cells__preserves_destination_order_and_the_issuing_tasks_current_value(self) -> None:
        x = VariableName("x")
        primary = make.artifact_section(
            primary=True, meta=WorkflowMeta(vars={x: make.string_config(default="initial")})
        )
        done = make.artifact_section(id=SectionId("done"), meta=OperationMeta(allowed_transitions=[]))
        source = make.artifact_section(
            id=SectionId("ask"),
            meta=OperationMeta(allowed_transitions=make.goto_transitions(make.SECONDARY_SECTION_ID, done.id)),
        )
        destination = make.artifact_section(
            id=make.SECONDARY_SECTION_ID,
            meta=OperationMeta(allowed_transitions=[], inputs=[x]),
        )
        request = make.action_request(operation_id=artifact_section_id(make.ARTIFACT_ID, source.id))
        issuer = make.task().replace(variables=make.variables(x=""))
        active = make.task(id=TaskId("T-2-c")).replace(variables=make.variables(x="active"))
        state = make.mutable_state(tasks=[issuer, active], action_requests=[request]).freeze()
        artifact = make.artifact([primary, source, done, destination])
        services = MachineServices(artifact=artifact, state=state, primitive=Primitive())

        with services_scope(services), project_config.scope(ProjectConfig(config_path=CONFIG_PATH)):
            [cell] = request.to_cells().unwrap()

        assert artifact.id in services.artifacts.viewed
        assert isinstance(cell, ActionRequestCell)
        assert cell.action_request_id == request.id
        assert cell.request == request.request
        assert cell.config_path == CONFIG_PATH
        assert cell.transitions == [
            ActionTransition(
                next_operation=make.SECONDARY_OPERATION_ID,
                inputs=[ActionInput(name=x, type=StringType.name, description=None, default="", is_local=False)],
            ),
            ActionTransition(next_operation=artifact_section_id(artifact.id, done.id), inputs=[]),
        ]

    def test_to_cells__prepends_the_issuing_operations_cells_to_the_saved_request(self) -> None:
        primary, source, destination = make.transition_artifact().sections
        kind = PythonPath(NormalizedRawIdPath("project.operations.review"))
        source = source.replace(kind=kind, description="Current description")
        artifact = make.artifact([primary, source, destination])
        request = make.action_request(operation_id=artifact_section_id(artifact.id, source.id), request="Saved text")
        issuer = make.task()
        active = make.task(id=TaskId("T-2-c"))
        state = make.mutable_state(tasks=[issuer, active], action_requests=[request]).freeze()
        services = MachineServices(artifact=artifact, state=state, primitive=_Review())

        with services_scope(services), project_config.scope(ProjectConfig(config_path=CONFIG_PATH)):
            owner, description, cell = request.to_cells().unwrap()

        assert services.primitives.resolved == [kind]
        assert owner == RenderedArtifactCell(artifact_id=artifact.id, content=f"{issuer.id} / {request.id}")
        assert description == RenderedArtifactCell(artifact_id=artifact.id, content="Current description")
        assert isinstance(cell, ActionRequestCell)
        assert cell.action_request_id == request.id
        assert cell.request == "Saved text"
        assert not services.state.saved

    def test_to_cells__propagates_session_state_changes(self) -> None:
        request = make.action_request()
        services = MachineServices()
        assert isinstance(services.caches.state, FakeStateStore)
        services.caches.state.errors = [SessionStateChangedExternally()]

        with services_scope(services), project_config.scope(ProjectConfig(config_path=CONFIG_PATH)):
            [error] = request.to_cells().unwrap_err()

        assert isinstance(error, SessionStateChangedExternally)

    def test_to_cells__propagates_the_last_destinations_input_error(self) -> None:
        primary = make.artifact_section(primary=True, meta=WorkflowMeta())
        first = make.artifact_section(id=SectionId("done"), meta=OperationMeta(allowed_transitions=[]))
        source = make.artifact_section(
            id=SectionId("ask"),
            meta=OperationMeta(allowed_transitions=make.goto_transitions(first.id, make.SECONDARY_SECTION_ID)),
        )
        invalid = OperationMeta(allowed_transitions=[], inputs=[VariableName("x")])
        last = make.artifact_section(id=make.SECONDARY_SECTION_ID, meta=invalid)
        artifact = make.artifact([primary, source, first, last])
        request = make.action_request(operation_id=artifact_section_id(make.ARTIFACT_ID, source.id))
        state = make.mutable_state(tasks=[make.task()], action_requests=[request]).freeze()
        services = MachineServices(artifact=artifact, state=state, primitive=Primitive())

        with services_scope(services), project_config.scope(ProjectConfig(config_path=CONFIG_PATH)):
            [error] = request.to_cells().unwrap_err()

        assert isinstance(error, UndeclaredOperationInput)
        assert error.variable_name == VariableName("x")
        assert error.section_id == last.id

    def test_to_cells__propagates_primitive_resolution_failures(self) -> None:
        request = make.action_request(operation_id=make.section_parts("start").full_id)
        state = make.mutable_state(tasks=[make.task()], action_requests=[request]).freeze()
        error = EnvironmentError(code="operation.unavailable", message="Operation unavailable")
        services = MachineServices(artifact=make.transition_artifact(), state=state, primitive_error=[error])

        with services_scope(services), project_config.scope(ProjectConfig(config_path=CONFIG_PATH)):
            assert request.to_cells().unwrap_err() == [error]

    def test_to_cells__propagates_supplementary_cell_errors_without_a_partial_request(self) -> None:
        request = make.action_request(operation_id=make.section_parts("start").full_id)
        state = make.mutable_state(tasks=[make.task()], action_requests=[request]).freeze()
        services = MachineServices(artifact=make.transition_artifact(), state=state, primitive=_UnavailableReview())

        with services_scope(services), project_config.scope(ProjectConfig(config_path=CONFIG_PATH)):
            [error] = request.to_cells().unwrap_err()

        assert error.code == "review.unavailable"
        assert error.scope == (f"Pending action request {request.id}",)
        assert not services.state.saved


class TestValidatePendingRequests:
    def test_accepts_an_empty_sequence(self) -> None:
        with services_scope(MachineServices()):
            validate_pending_requests([]).unwrap()

    def test_accepts_a_request_with_a_resolvable_destination(self) -> None:
        request = make.action_request(operation_id=artifact_section_id(make.ARTIFACT_ID, "start"))
        services = MachineServices(artifact=make.transition_artifact())

        with services_scope(services):
            validate_pending_requests([request]).unwrap()

    def test_preserves_the_first_failure_and_identifies_the_request(self) -> None:
        valid = make.action_request(operation_id=artifact_section_id(make.ARTIFACT_ID, "start"))
        broken = make.action_request(id=ActionRequestId("AR-4-e"), operation_id=make.SECONDARY_OPERATION_ID)
        missing = make.action_request(
            id=ActionRequestId("AR-5-f"), operation_id=artifact_section_id(make.ARTIFACT_ID, "removed")
        )
        services = MachineServices(artifact=make.transition_artifact())

        with services_scope(services):
            [error] = validate_pending_requests([valid, broken, missing]).unwrap_err()

        assert isinstance(error, NoActionDestinations)
        assert error.artifact_id == make.ARTIFACT_ID
        assert error.section_id == make.SECONDARY_SECTION_ID
        assert any(str(broken.id) in scope for scope in error.scope)


class TestDescribeOperationInputs:
    def test_uses_current_workflow_values_and_fresh_local_defaults_in_input_order(self) -> None:
        x, y, z, w = map(VariableName, "xyzw")
        workflow_vars = {x: make.string_config(default="initial"), y: make.string_config()}
        meta = OperationMeta(
            allowed_transitions=[],
            inputs=[z, y, x, w],
            vars={
                w: VariableConfig.model_validate({"type": "integer"}),
                z: VariableConfig.model_validate({"type": "decimal", "default": "12.3400", "description": "Price"}),
                VariableName("other"): make.string_config(default="private"),
            },
        )

        inputs = _describe_operation_inputs(meta, workflow_vars, make.variables(x=""))

        assert inputs == [
            ActionInput(name=z, type=DecimalType.name, description="Price", default="12.3400", is_local=True),
            ActionInput(name=y, type=StringType.name, description=None, default=None, is_local=False),
            ActionInput(name=x, type=StringType.name, description=None, default="", is_local=False),
            ActionInput(name=w, type=IntegerType.name, description=None, default=None, is_local=True),
        ]

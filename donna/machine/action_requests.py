from collections.abc import Sequence
from typing import TYPE_CHECKING

from llm_tool_cli.config.project import project_config
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import error_scope
from llm_tool_cli.core.result import Ok, Result, unwrap_to_error
from llm_tool_cli.protocol.logic_cells.base import LogicCell

from donna.domain.artifact_ids import ArtifactSectionId, split_artifact_section_id
from donna.domain.internal_ids import ActionRequestId, TaskId
from donna.machine.caches import caches
from donna.machine.operations import resolve_action_destinations
from donna.protocol import ActionInput, ActionRequestCell, ActionTransition

if TYPE_CHECKING:
    from donna.machine.operations import OperationMeta, VariableDeclarations
    from donna.machine.tasks import VariableValues


class ActionRequest(BaseEntity):
    id: ActionRequestId | None
    task_id: TaskId
    request: str
    operation_id: ArtifactSectionId
    title: str = "unknown"  # TODO: remove default value after 2026.05.01

    @classmethod
    def build(cls, title: str, request: str, operation_id: ArtifactSectionId, task_id: TaskId) -> "ActionRequest":
        return cls(
            id=None,
            task_id=task_id,
            request=request,
            operation_id=operation_id,
            title=title,
        )

    @unwrap_to_error
    def to_cells(self) -> Result[list[LogicCell]]:
        """Project the issuing operation's supplementary cells and the saved request.

        Bind the machine caches and project configuration before calling this method.
        """
        assert self.id is not None
        services = caches.get()
        task = services.state.load().unwrap().get_task(self.task_id)
        parts = split_artifact_section_id(self.operation_id)
        assert parts is not None
        artifact = services.artifacts.load_for_view(parts.artifact_id).unwrap()
        section = artifact.get_section(parts.section_id).unwrap()
        primitive = services.primitives.resolve(section.kind).unwrap()
        with error_scope(f"Pending action request {self.id}", environment=True):
            cells = primitive.supplementary_action_request_cells(task, artifact, section.id, self.id).unwrap()

        workflow_vars, destinations = resolve_action_destinations(self.operation_id).unwrap()
        transitions = [
            ActionTransition(
                next_operation=operation_id,
                inputs=_describe_operation_inputs(destination, workflow_vars, task.variables),
            )
            for operation_id, destination in destinations.items()
        ]
        request = ActionRequestCell(
            action_request_id=self.id,
            request=self.request,
            config_path=project_config.get().config_path,
            transitions=transitions,
        )
        return Ok([*cells, request])


@unwrap_to_error
def validate_pending_requests(requests: Sequence[ActionRequest]) -> Result[None]:
    """Check each request against the current workflow in session order.

    Bind the machine caches first. The first failing request adds its ID to the error scope.
    """
    for request in requests:
        with error_scope(f"Pending action request {request.id}", environment=True):
            resolve_action_destinations(request.operation_id).unwrap()
    return Ok(None)


def _describe_operation_inputs(
    destination: "OperationMeta", workflow_vars: "VariableDeclarations", values: "VariableValues"
) -> list[ActionInput]:
    inputs = []
    for name in destination.inputs:
        is_local = name in destination.vars
        declaration = destination.vars[name] if is_local else workflow_vars[name]
        if destination.requires_assignment(name, values.keys()):
            default = None
        elif is_local:
            default = declaration.type.format_text(declaration.default)
        else:
            current = values[name]
            default = current.type.format_text(current.value)
        inputs.append(
            ActionInput(
                name=name,
                type=declaration.type.name,
                description=declaration.description,
                default=default,
                is_local=is_local,
            )
        )
    return inputs

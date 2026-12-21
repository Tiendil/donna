from collections.abc import Sequence
from typing import TYPE_CHECKING

from llm_tool_cli.config.project import project_config
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.errors import error_scope
from llm_tool_cli.core.result import Ok, Result, unwrap_to_error

from donna.domain.artifact_ids import ArtifactSectionId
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
    def to_cell(self) -> Result[ActionRequestCell]:
        """Project a pending request from the current saved session using its issuing task.

        Bind the machine caches and project configuration before calling this method.
        """
        assert self.id is not None
        task = caches.get().state.load().unwrap().get_task(self.task_id)
        workflow_vars, destinations = resolve_action_destinations(self.operation_id).unwrap()
        transitions = [
            ActionTransition(
                next_operation=operation_id,
                inputs=_describe_operation_inputs(destination, workflow_vars, task.variables),
            )
            for operation_id, destination in destinations.items()
        ]
        return Ok(
            ActionRequestCell(
                action_request_id=self.id,
                request=self.request,
                config_path=project_config.get().config_path,
                transitions=transitions,
            )
        )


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

"""Project the saved invocation stack and queue using current section titles."""

from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error

from donna.diagram.entities import Diagram, Edge, EdgeKind, ElementId, Node
from donna.domain.artifact_ids import ArtifactSectionId, artifact_section_id, split_artifact_section_id
from donna.domain.internal_ids import TaskId
from donna.machine.caches import caches
from donna.machine.errors import SessionStateUnreadable
from donna.machine.operations import OperationMeta, get_workflow_meta
from donna.machine.state import ConsistentState
from donna.machine.tasks import ReturnToCaller, Task, WorkUnit
from donna.presentation import Shape


@unwrap_to_error
def _operation_title(operation_id: ArtifactSectionId, ids: bool, *, startup: bool = False) -> Result[str]:
    section = caches.get().artifacts.load_section_for_view(operation_id).unwrap()
    if startup:
        get_workflow_meta(section).unwrap()
    elif not isinstance(section.meta, OperationMeta):
        return Err([SessionStateUnreadable(reason=f"Section `{operation_id}` is no longer an operation.")])
    return Ok(f"{section.diagram.label} · {section.id}" if ids else section.diagram.label)


@unwrap_to_error
def _call_label(task: Task, ids: bool) -> Result[str]:
    saved = task.return_to
    if not isinstance(saved, ReturnToCaller):
        return Ok("run")
    caller = split_artifact_section_id(saved.caller.operation_id)
    assert caller is not None
    resume = artifact_section_id(caller.artifact_id, saved.next_operation_id.id)
    title = _operation_title(saved.caller.operation_id, ids).unwrap()
    destination = _operation_title(resume, ids).unwrap()
    return Ok(f"run_workflow · {title} · Resume at {destination}")


@unwrap_to_error
def _invocation_label(state: ConsistentState, task: Task, ids: bool) -> Result[str]:
    section = caches.get().artifacts.load_section_for_view(task.workflow_id).unwrap()
    get_workflow_meta(section).unwrap()
    parts = [section.diagram.label]
    if ids:
        parts.append(section.artifact_id)
    parts.append(task.id)
    if state.is_task_active(task.id):
        parts.extend(["Active", "Can continue" if state.has_work() else "Cannot continue"])
    else:
        parts.append("Suspended")
    return Ok(" · ".join(parts))


@unwrap_to_error
def _stack(state: ConsistentState, diagram: Diagram, ids: bool) -> Result[dict[TaskId, ElementId]]:
    tasks: dict[TaskId, ElementId] = {}
    previous = None
    for index, task in enumerate(state.tasks):
        node = ElementId(f"task_{index}")
        tasks[task.id] = node
        label = _invocation_label(state, task, ids).unwrap()
        diagram.nodes.append(Node(id=node, label=label, shape=Shape.subroutine))
        if previous is not None:
            diagram.edges.append(Edge(source=previous, target=node, label=_call_label(task, ids).unwrap()))
        previous = node
    return Ok(tasks)


def _queue_status(unit: WorkUnit, next_unit: WorkUnit | None) -> str:
    if not unit.awaiting_retry:
        return "Queued"
    return "Continue will retry" if next_unit is not None and unit.id == next_unit.id else "Retry"


@unwrap_to_error
def session_diagram(state: ConsistentState, *, ids: bool) -> Result[Diagram]:
    """Use the same request order as details and the same per-task queue order as continue."""
    if not state.tasks:
        return Ok(Diagram(nodes=[Node(id=ElementId("idle"), label="Idle", shape=Shape.stadium)]))

    diagram = Diagram()
    tasks = _stack(state, diagram, ids).unwrap()
    for index, request in enumerate(state.action_requests):
        node = ElementId(f"request_{index}")
        title = _operation_title(request.operation_id, ids).unwrap()
        diagram.nodes.append(Node(id=node, label=f"Pending · {request.id} · {title}", shape=Shape.rounded))
        diagram.edges.append(Edge(source=tasks[request.task_id], target=node, kind=EdgeKind.reference))

    next_unit = state.get_next_work_unit()
    queues: dict[TaskId, list[ElementId]] = {}
    for index, unit in enumerate(state.work_units):
        task_id = unit.visit.task_id
        queue = queues.setdefault(task_id, [])
        node = ElementId(f"queued_{index}")
        startup = unit.visit.operation_id == state.get_task(task_id).workflow_id
        title = _operation_title(unit.visit.operation_id, ids, startup=startup).unwrap()
        status = _queue_status(unit, next_unit)
        shape = Shape.hexagon if unit.awaiting_retry else Shape.rectangle
        diagram.nodes.append(Node(id=node, label=f"{status} {len(queue) + 1} · {title}", shape=shape))
        diagram.edges.append(Edge(source=tasks[task_id], target=node, kind=EdgeKind.reference))
        if queue:
            diagram.edges.append(Edge(source=queue[-1], target=node))
        queue.append(node)
    return Ok(diagram)

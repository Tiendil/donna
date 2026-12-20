from donna.domain.artifact_ids import ArtifactId, ArtifactSectionId
from donna.domain.entities import VariableValue
from donna.domain.id_paths import NormalizedRawIdPath
from donna.domain.ids import SectionId, VariableName
from donna.domain.internal_ids import ActionRequestId, TaskId, WorkUnitId
from donna.domain.python_path import PythonPath
from donna.domain.variable_types import IntegerType, StringType
from donna.machine.action_requests import ActionRequest
from donna.machine.artifacts import Artifact, ArtifactSection, ArtifactSectionMeta
from donna.machine.state import MutableState
from donna.machine.tasks import Task, VariableValues, WorkUnit
from donna.machine.templates import ArtifactRenderContext, RenderMode
from donna.machine.templates_context import DirectiveContext

ARTIFACT_ID = ArtifactId("@/workflows/test.donna.md")
PRIMARY_SECTION_ID = SectionId("workflow")
SECONDARY_SECTION_ID = SectionId("next")
PRIMITIVE_PATH = PythonPath(NormalizedRawIdPath("donna.machine.tests.test_primitives.sample_primitive"))
PRIMARY_OPERATION_ID = ArtifactSectionId("@/workflows/test.donna.md:workflow")
SECONDARY_OPERATION_ID = ArtifactSectionId("@/workflows/test.donna.md:next")
TASK_ID = TaskId("T-1-b")
WORK_UNIT_ID = WorkUnitId("WU-2-c")
ACTION_REQUEST_ID = ActionRequestId("AR-3-d")


def artifact_section(  # noqa: CFQ002
    *,
    id: SectionId = PRIMARY_SECTION_ID,
    artifact_id: ArtifactId = ARTIFACT_ID,
    kind: PythonPath = PRIMITIVE_PATH,
    title: str = "Workflow",
    description: str = "Workflow description",
    primary: bool = False,
    meta: ArtifactSectionMeta | None = None,
) -> ArtifactSection:
    return ArtifactSection(
        id=id,
        artifact_id=artifact_id,
        kind=kind,
        title=title,
        description=description,
        primary=primary,
        meta=meta or ArtifactSectionMeta(),
    )


def artifact(sections: list[ArtifactSection] | None = None) -> Artifact:
    if sections is None:
        sections = [artifact_section(primary=True)]

    return Artifact(id=ARTIFACT_ID, sections=sections)


def directive_context(
    *,
    artifact_id: ArtifactId = ARTIFACT_ID,
    render_mode: RenderMode = RenderMode.view,
    current_task: Task | None = None,
    current_work_unit: WorkUnit | None = None,
) -> DirectiveContext:
    return DirectiveContext(
        artifact_id=artifact_id,
        render_context=ArtifactRenderContext(
            primary_mode=render_mode,
            current_task=current_task,
            current_work_unit=current_work_unit,
        ),
    )


def variable(value: str | int) -> VariableValue[object]:
    if isinstance(value, str):
        return VariableValue.from_builtin(StringType, value)
    return VariableValue.from_builtin(IntegerType, value)


def variables(**values: str | int) -> VariableValues:
    return {VariableName(name): variable(value) for name, value in values.items()}


def task(*, id: TaskId = TASK_ID, workflow_id: ArtifactSectionId = PRIMARY_OPERATION_ID) -> Task:
    return Task.build(id=id, workflow_id=workflow_id)


def work_unit(
    *,
    id: WorkUnitId = WORK_UNIT_ID,
    task_id: TaskId = TASK_ID,
    operation_id: ArtifactSectionId = PRIMARY_OPERATION_ID,
    variables: VariableValues | None = None,
) -> WorkUnit:
    return WorkUnit.build(id=id, task_id=task_id, operation_id=operation_id, variables=variables)


def action_request(
    *,
    id: ActionRequestId | None = ACTION_REQUEST_ID,
    task_id: TaskId = TASK_ID,
    title: str = "Action title",
    request: str = "Do the thing",
    operation_id: ArtifactSectionId = PRIMARY_OPERATION_ID,
) -> ActionRequest:
    return ActionRequest(id=id, task_id=task_id, title=title, request=request, operation_id=operation_id)


def mutable_state(
    *,
    tasks: list[Task] | None = None,
    work_units: list[WorkUnit] | None = None,
    action_requests: list[ActionRequest] | None = None,
    started: bool = True,
    last_id: int = 0,
) -> MutableState:
    return MutableState(
        tasks=tasks or [],
        work_units=work_units or [],
        action_requests=action_requests or [],
        started=started,
        last_id=last_id,
    )

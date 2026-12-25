from donna.domain.artifact_ids import ArtifactId, ArtifactSectionId, ArtifactSectionParts, artifact_section_id
from donna.domain.entities import VariableValue
from donna.domain.id_paths import NormalizedRawIdPath
from donna.domain.ids import SectionId, VariableName
from donna.domain.internal_ids import ActionRequestId, TaskId, WorkUnitId
from donna.domain.python_path import PythonPath
from donna.domain.variable_types import IntegerType, StringType
from donna.machine.action_requests import ActionRequest
from donna.machine.artifacts import (
    Artifact,
    ArtifactSection,
    ArtifactSectionConfig,
    ArtifactSectionMeta,
    VariableConfig,
)
from donna.machine.calls import ChildOutput, OperationCall
from donna.machine.operations import (
    FsmMode,
    OperationConfig,
    OperationMeta,
    Transition,
    WorkflowCallMeta,
    WorkflowMeta,
)
from donna.machine.state import MutableState
from donna.machine.tasks import OperationVisit, ReturnToCli, Task, VariableValues, WorkUnit
from donna.machine.templates import ArtifactRenderContext, RenderMode
from donna.machine.templates_context import DirectiveContext

ARTIFACT_ID = ArtifactId("@/workflows/test.donna.md")
CHILD_ID = ArtifactId("@/workflows/child.donna.md")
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
    config = (
        OperationConfig(id=id, kind=kind, fsm_mode=meta.fsm_mode)
        if isinstance(meta, OperationMeta)
        else ArtifactSectionConfig(id=id, kind=kind)
    )
    return ArtifactSection(
        id=id,
        artifact_id=artifact_id,
        kind=kind,
        title=title,
        description=description,
        primary=primary,
        meta=meta or ArtifactSectionMeta(),
        diagram=config.resolve_diagram(title),
    )


def artifact(sections: list[ArtifactSection] | None = None) -> Artifact:
    if sections is None:
        sections = [artifact_section(primary=True)]

    return Artifact(id=ARTIFACT_ID, sections=sections)


def goto_transitions(*destination_ids: SectionId) -> list[Transition]:
    return [Transition(destination_id=target, field="goto", inputs_from=None) for target in destination_ids]


def section_parts(section: str, artifact_id: ArtifactId = ARTIFACT_ID) -> ArtifactSectionParts:
    return ArtifactSectionParts(
        full_id=artifact_section_id(artifact_id, section), artifact_id=artifact_id, section_id=SectionId(section)
    )


class SourceMeta(OperationMeta):
    extra_sources = {VariableName("generated"): StringType.name}


def transition_artifact(*inputs: str) -> Artifact:
    workflow = artifact_section(
        primary=True,
        meta=WorkflowMeta(
            inputs=[VariableName("requested")],
            vars={
                VariableName("requested"): string_config(),
                VariableName("report"): string_config(default="default"),
                VariableName("pending"): string_config(),
                VariableName("price"): VariableConfig.model_validate({"type": "decimal"}),
            },
        ),
    )
    source = artifact_section(
        id=SectionId("start"),
        meta=SourceMeta(
            allowed_transitions=goto_transitions(SECONDARY_SECTION_ID),
            inputs=[VariableName("incoming")],
            vars={
                VariableName("incoming"): string_config(),
                VariableName("label"): string_config(default=""),
                VariableName("count"): VariableConfig.model_validate({"type": "integer", "default": 0}),
                VariableName("unassigned"): string_config(),
            },
        ),
    )
    destination = artifact_section(
        id=SECONDARY_SECTION_ID,
        meta=OperationMeta(
            fsm_mode=FsmMode.final,
            allowed_transitions=[],
            inputs=[VariableName(name) for name in inputs],
            vars={
                VariableName("message"): string_config(),
                VariableName("copy"): string_config(),
                VariableName("attempt"): VariableConfig.model_validate({"type": "integer", "default": 0}),
            },
        ),
    )
    return artifact([workflow, source, destination])


def workflow_call(
    name: str,
    owner: ArtifactId = ARTIFACT_ID,
    *,
    outputs_from: dict[str, str],
    inputs_from: dict[str, str] | None = None,
    next_inputs_from: dict[str, str | ChildOutput] | None = None,
) -> ArtifactSection:
    route = OperationCall.model_validate({"id": "next", "inputs_from": next_inputs_from or {}})
    meta = WorkflowCallMeta(
        workflow_id=CHILD_ID,
        inputs_from={VariableName(key): VariableName(value) for key, value in (inputs_from or {}).items()},
        outputs_from={VariableName(key): VariableName(value) for key, value in outputs_from.items()},
        vars={VariableName("local"): string_config(), VariableName("label"): string_config(default="default")},
        allowed_transitions=[Transition.automatic("next", route)],
    )
    return artifact_section(id=SectionId(name), artifact_id=owner, meta=meta)


def recursive_workflow() -> Artifact:
    x, pending, copy = map(VariableName, ("x", "pending", "copy"))
    workflow = WorkflowMeta(vars={x: string_config(default="child"), pending: string_config()}, outputs=[x])
    call = WorkflowCallMeta(
        workflow_id=ARTIFACT_ID,
        inputs_from={},
        allowed_transitions=[Transition(destination_id=SECONDARY_SECTION_ID, field="next", inputs_from={copy: x})],
        vars={VariableName("label"): string_config(default="default")},
        outputs_from={x: x},
    )
    destination = OperationMeta(allowed_transitions=[], vars={copy: string_config()}, inputs=[copy])
    return artifact(
        [
            artifact_section(primary=True, meta=workflow),
            artifact_section(id=SectionId("call"), meta=call),
            artifact_section(id=SECONDARY_SECTION_ID, meta=destination),
        ]
    )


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


def string_config(*, default: str | None = None) -> VariableConfig:
    config = {"type": "string"}
    if default is not None:
        config["default"] = default
    return VariableConfig.model_validate(config)


def variable(value: str | int) -> VariableValue[object]:
    if isinstance(value, str):
        return VariableValue.from_builtin(StringType, value)
    return VariableValue.from_builtin(IntegerType, value)


def variables(**values: str | int) -> VariableValues:
    return {VariableName(name): variable(value) for name, value in values.items()}


def task(*, id: TaskId = TASK_ID, workflow_id: ArtifactSectionId = PRIMARY_OPERATION_ID) -> Task:
    return Task.build(id=id, workflow_id=workflow_id, return_to=ReturnToCli())


def work_unit(
    *,
    id: WorkUnitId = WORK_UNIT_ID,
    task_id: TaskId = TASK_ID,
    operation_id: ArtifactSectionId = PRIMARY_OPERATION_ID,
    variables: VariableValues | None = None,
) -> WorkUnit:
    visit = OperationVisit(task_id=task_id, operation_id=operation_id, variables=variables or {})
    return WorkUnit.build(id=id, visit=visit)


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

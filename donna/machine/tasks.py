import copy
from collections.abc import Mapping
from typing import TYPE_CHECKING

from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.result import Ok, Result, unwrap_to_error
from llm_tool_cli.output import output

from donna.domain.artifact_ids import ArtifactSectionId, split_artifact_section_id
from donna.domain.entities import VariableValue
from donna.domain.ids import VariableName
from donna.domain.internal_ids import TaskId, WorkUnitId
from donna.machine.caches import caches
from donna.machine.context import execution_context

if TYPE_CHECKING:
    from donna.machine.changes import Change

type VariableValues = dict[VariableName, VariableValue[object]]


class Task(BaseEntity):
    id: TaskId
    workflow_id: ArtifactSectionId
    variables: VariableValues

    @classmethod
    def build(
        cls,
        id: TaskId,
        workflow_id: ArtifactSectionId,
        variables: Mapping[VariableName, VariableValue[object]] | None = None,
    ) -> "Task":
        return cls(
            id=id,
            workflow_id=workflow_id,
            variables=copy.deepcopy(dict(variables)) if variables is not None else {},
        )


class WorkUnit(BaseEntity):
    id: WorkUnitId
    task_id: TaskId
    operation_id: ArtifactSectionId
    variables: VariableValues
    awaiting_retry: bool = False

    @classmethod
    def build(
        cls,
        id: WorkUnitId,
        task_id: TaskId,
        operation_id: ArtifactSectionId,
        variables: Mapping[VariableName, VariableValue[object]] | None = None,
    ) -> "WorkUnit":
        return cls(
            task_id=task_id,
            id=id,
            operation_id=operation_id,
            variables=copy.deepcopy(dict(variables)) if variables is not None else {},
        )

    @unwrap_to_error
    def run(self, task: Task) -> Result[list["Change"]]:
        execution = execution_context.get().replace(current_task_id=task.id, current_operation_id=self.operation_id)
        with execution_context.scope(execution):
            operation_parts = split_artifact_section_id(self.operation_id)
            assert operation_parts is not None
            artifact = caches.get().artifacts.load_for_execution(operation_parts.artifact_id, task, self).unwrap()
            operation = artifact.get_section(operation_parts.section_id).unwrap()
            operation_kind = caches.get().primitives.resolve(operation.kind).unwrap()

            output.get().journal(operation.title, actor_id="donna").unwrap()

            changes = operation_kind.execute_section(task, self, artifact, operation.id).unwrap()

        return Ok(changes)

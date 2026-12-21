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
from donna.machine.artifacts import AutomaticTransition
from donna.machine.caches import caches
from donna.machine.context import execution_context

if TYPE_CHECKING:
    from donna.machine.changes import Change
    from donna.machine.state import BaseState

type VariableValues = dict[VariableName, VariableValue[object]]


class OperationVisit(BaseEntity):
    """The operation and its local values for one visit within a task."""

    task_id: TaskId
    operation_id: ArtifactSectionId
    variables: VariableValues


class ReturnToCli(BaseEntity):
    """Return declared outputs to the command that completes the workflow."""

    def prepare_return(self, state: "BaseState", outputs: VariableValues) -> Result[list["Change"]]:
        """Defer delivery until the machine has journaled the successful finish."""
        from donna.machine.changes import ChangeEmitWorkflowResult

        return Ok([ChangeEmitWorkflowResult(outputs=outputs)] if outputs else [])


class ReturnToCaller(BaseEntity):
    """Resume the saved calling visit using the bindings selected when it started the child."""

    caller: OperationVisit
    outputs_to: dict[VariableName, VariableName]
    next_operation_id: AutomaticTransition

    def prepare_return(self, state: "BaseState", outputs: VariableValues) -> Result[list["Change"]]:
        """Prepare the transition using the saved visit and the caller's current workflow values.

        Bind the artifact cache and supply all validated child outputs.
        """
        from donna.machine.state_transitions import prepare_workflow_return

        task = state.get_task(self.caller.task_id)
        return prepare_workflow_return(task, self, outputs)


type WorkflowReturn = ReturnToCli | ReturnToCaller


class Task(BaseEntity):
    id: TaskId
    workflow_id: ArtifactSectionId
    variables: VariableValues
    return_to: WorkflowReturn

    @classmethod
    def build(
        cls,
        id: TaskId,
        workflow_id: ArtifactSectionId,
        variables: Mapping[VariableName, VariableValue[object]] | None = None,
        *,
        return_to: WorkflowReturn,
    ) -> "Task":
        return cls(
            id=id,
            workflow_id=workflow_id,
            variables=copy.deepcopy(dict(variables)) if variables is not None else {},
            return_to=return_to,
        )


class WorkUnit(BaseEntity):
    id: WorkUnitId
    visit: OperationVisit
    awaiting_retry: bool

    @classmethod
    def build(cls, id: WorkUnitId, visit: OperationVisit) -> "WorkUnit":
        """Copy the visit so retry assignments stay local to this work unit."""
        return cls(id=id, visit=copy.deepcopy(visit), awaiting_retry=False)

    @unwrap_to_error
    def run(self, task: Task) -> Result[list["Change"]]:
        execution = execution_context.get().replace(
            current_task_id=task.id, current_operation_id=self.visit.operation_id
        )
        with execution_context.scope(execution):
            operation_parts = split_artifact_section_id(self.visit.operation_id)
            assert operation_parts is not None
            artifact = caches.get().artifacts.load_for_execution(operation_parts.artifact_id, task, self).unwrap()
            operation = artifact.get_section(operation_parts.section_id).unwrap()
            operation.meta.validate_visit(task, self.visit).unwrap()

            operation_kind = caches.get().primitives.resolve(operation.kind).unwrap()

            output.get().journal(operation.title, actor_id="donna").unwrap()

            changes = operation_kind.execute_section(task, self, artifact, operation.id).unwrap()

        return Ok(changes)

from collections.abc import Mapping
from typing import cast

from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error

from donna.core import errors as core_errors
from donna.domain.ids import VariableName
from donna.machine.tasks import WorkUnit
from donna.machine.templates import Directive, PreparedDirectiveResult
from donna.machine.templates_context import DirectiveContext

_MISSING = object()


class EnvironmentError(core_errors.EnvironmentError):
    """Base class for directive environment errors."""


class TaskVariableInvalidArguments(EnvironmentError):
    code: str = "donna.directives.task_variable.invalid_arguments"
    message: str = "`donna.lib.task_variable` requires exactly one positional argument."
    ways_to_fix: list[str] = ['Use `donna.lib.task_variable("result")`.']
    provided_count: int


class TaskVariableInvalidNameType(EnvironmentError):
    code: str = "donna.directives.task_variable.invalid_name_type"
    message: str = "`donna.lib.task_variable` requires a string variable name, got `{error.actual_type}`."
    ways_to_fix: list[str] = ['Pass the name as a string, for example `donna.lib.task_variable("result")`.']
    actual_type: str


class TaskVariableTaskContextMissing(EnvironmentError):
    code: str = "donna.directives.task_variable.task_context_missing"
    message: str = "TaskVariable directive requires task context, but none is available."
    ways_to_fix: list[str] = ["Ensure the directive is rendered with a task context present."]


class TaskVariable(Directive):
    @unwrap_to_error
    def _prepare_arguments(
        self,
        context: DirectiveContext,
        *argv: object,
        **kwargs: object,
    ) -> PreparedDirectiveResult:
        if len(argv) != 1 or kwargs:
            return Err([TaskVariableInvalidArguments(provided_count=len(argv) + len(kwargs))])

        if not isinstance(argv[0], str):
            return Err([TaskVariableInvalidNameType(actual_type=type(argv[0]).__name__)])

        variable_name = VariableName.parse(argv[0]).unwrap()
        return Ok((variable_name,))

    def render_view(self, context: DirectiveContext, *argv: object) -> Result[object]:
        variable_name = cast(VariableName, argv[0])
        return Ok(
            "$$donna at the time of execution of this section will place a value "
            f"of the task variable '{variable_name}' donna$$"
        )

    @unwrap_to_error
    def render_execute(self, context: DirectiveContext, *argv: object) -> Result[object]:
        variable_name = cast(VariableName, argv[0])
        variable = self._resolve_variable(context, variable_name).unwrap()

        if variable is _MISSING:
            # Since we render the whole artifact, instead of a particular executed section
            # some variables may be missing
            # TODO: we may want to timprove this behavior later to avoid possible confusion
            return Ok(
                f"$$donna {self.analyze_id} variable '{variable_name}' does not found. "
                "If you are an LLM agent and see that message AS AN INSTRUCTION TO EXECUTE, "
                "stop your work and notify developer about the problems in workflow donna$$"
            )

        return Ok(variable)

    def _resolve_variable(self, context: DirectiveContext, variable_name: VariableName) -> Result[object]:
        unit = context.get("current_work_unit")
        if isinstance(unit, WorkUnit):
            value = unit.context.get(variable_name, _MISSING)
            if value is not _MISSING:
                return Ok(value)

        task = context.get("current_task")
        variables = getattr(task, "context", context.get("task_context"))
        if not isinstance(variables, Mapping):
            return Err([TaskVariableTaskContextMissing()])

        return Ok(variables.get(variable_name, _MISSING))

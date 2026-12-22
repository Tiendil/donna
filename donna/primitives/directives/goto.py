from typing import cast

from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error

from donna.core import errors as core_errors
from donna.domain.ids import SectionId
from donna.machine.templates import Directive, DirectiveAnalysis, PreparedDirectiveResult
from donna.machine.templates_context import DirectiveContext


class EnvironmentError(core_errors.EnvironmentError):
    """Base class for directive environment errors."""


class GoToInvalidArguments(EnvironmentError):
    code: str = "donna.directives.goto.invalid_arguments"
    message: str = "GoTo directive requires exactly one argument: next_operation_id (got {error.provided_count})."
    ways_to_fix: list[str] = ["Provide exactly one argument: next_operation_id."]
    provided_count: int


class GoTo(Directive):
    @unwrap_to_error
    def _prepare_arguments(
        self,
        context: DirectiveContext,
        *argv: object,
        **kwargs: object,
    ) -> PreparedDirectiveResult:
        if argv is None or len(argv) != 1:
            return Err([GoToInvalidArguments(provided_count=0 if argv is None else len(argv))])

        section_id = SectionId.parse(str(argv[0])).unwrap()
        return Ok((section_id,))

    def render_view(self, context: DirectiveContext, *argv: object) -> Result[object]:
        return Ok(argv[0])

    def render_analyze(self, context: DirectiveContext, *argv: object) -> Result[DirectiveAnalysis]:
        return Ok(DirectiveAnalysis(transitions=[cast(SectionId, argv[0])]))

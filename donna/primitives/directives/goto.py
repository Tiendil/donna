import shlex
from typing import cast

from llm_tool_cli.config.project import project_config
from llm_tool_cli.config.runtime import runtime_config
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error

from donna.core import errors as core_errors
from donna.domain.artifact_ids import ArtifactId, ArtifactSectionId, artifact_section_id, split_artifact_section_id
from donna.domain.ids import SectionId
from donna.machine.templates import Directive, PreparedDirectiveResult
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

        artifact_id = cast(ArtifactId, context["artifact_id"])

        section_id = SectionId.parse(str(argv[0])).unwrap()
        next_operation_id = artifact_section_id(artifact_id, section_id)

        return Ok((next_operation_id,))

    def render_view(self, context: DirectiveContext, *argv: object) -> Result[object]:
        next_operation_id = cast(ArtifactSectionId, argv[0])
        protocol = runtime_config.get().protocol.value
        config_path = project_config.get().config_path
        arguments = [
            "donna",
            "-p",
            protocol,
            "--config",
            str(config_path),
            "complete-action-request",
            "<action-request-id>",
            next_operation_id,
        ]
        return Ok(shlex.join(arguments))

    def render_analyze(self, context: DirectiveContext, *argv: object) -> Result[object]:
        next_operation_id = cast(ArtifactSectionId, argv[0])
        parts = split_artifact_section_id(next_operation_id)
        assert parts is not None
        return Ok(f"$$donna {self.analyze_id} {parts.section_id} donna$$")

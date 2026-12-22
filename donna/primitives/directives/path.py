import enum

from llm_tool_cli.config.project import project_config
from llm_tool_cli.core.result import Err, Ok, Result, unwrap_to_error
from llm_tool_cli.paths import PathInput, resolve_project_path

from donna.core import errors as core_errors
from donna.machine.templates import Directive, DirectiveAnalysis, PreparedDirectiveResult
from donna.machine.templates_context import DirectiveContext
from donna.workspaces.paths import normalize_project_path


class PathRenderMode(enum.StrEnum):
    project = "project"
    absolute = "absolute"


class EnvironmentError(core_errors.EnvironmentError):
    """Base class for directive environment errors."""


class PathInvalidArguments(EnvironmentError):
    code: str = "donna.directives.path.invalid_arguments"
    message: str = (
        "Path directive requires exactly one path argument and an optional mode keyword "
        "(got {error.provided_count} positional arguments)."
    )
    ways_to_fix: list[str] = ['Use `donna.lib.path("<path>")` or `donna.lib.path("<path>", mode="absolute")`.']
    provided_count: int


class PathInvalidKeywordArguments(EnvironmentError):
    code: str = "donna.directives.path.invalid_keyword_arguments"
    message: str = "Path directive received unsupported keyword arguments: {error.keywords}."
    ways_to_fix: list[str] = ['Use only the optional `mode` keyword: `mode="project"` or `mode="absolute"`.']
    keywords: list[str]


class PathInvalidMode(EnvironmentError):
    code: str = "donna.directives.path.invalid_mode"
    message: str = "Path directive mode must be `project` or `absolute`, got `{error.mode}`."
    ways_to_fix: list[str] = ['Use `mode="project"` or `mode="absolute"`.']
    mode: str


class Path(Directive):
    def _prepare_arguments(
        self,
        context: DirectiveContext,
        *argv: object,
        **kwargs: object,
    ) -> PreparedDirectiveResult:
        if argv is None or len(argv) != 1:
            return Err([PathInvalidArguments(provided_count=0 if argv is None else len(argv))])

        extra_keywords = sorted(set(kwargs) - {"mode"})
        if extra_keywords:
            return Err([PathInvalidKeywordArguments(keywords=extra_keywords)])

        try:
            mode = PathRenderMode(str(kwargs.get("mode", PathRenderMode.project)))
        except ValueError:
            return Err([PathInvalidMode(mode=str(kwargs.get("mode")))])

        return Ok((str(argv[0]), mode))

    @unwrap_to_error
    def render_view(self, context: DirectiveContext, *argv: object) -> Result[object]:
        raw_path = str(argv[0])
        mode: PathRenderMode = argv[1]  # type: ignore[assignment]
        project_root = project_config.get().project_dir

        normalized = normalize_project_path(
            raw_path, PathInput(project_root), relative_to=context.artifact_id
        ).unwrap()

        if mode == PathRenderMode.project:
            return Ok(normalized)

        absolute = resolve_project_path(normalized, project_root).unwrap()

        return Ok(str(absolute))

    @unwrap_to_error
    def render_analyze(self, context: DirectiveContext, *argv: object) -> Result[DirectiveAnalysis]:
        path = self.render_view(context, *argv).unwrap()
        return Ok(DirectiveAnalysis(resolved_path=str(path)))

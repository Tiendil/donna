from __future__ import annotations

import enum
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Self, SupportsIndex, TypeAlias, assert_never

import pydantic
from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.result import Ok, Result
from llm_tool_cli.paths import ProjectPathId

from donna.domain.ids import SectionId, VariableName
from donna.machine.tasks import Task, WorkUnit

if TYPE_CHECKING:
    from donna.machine.templates_context import DirectiveContext

PreparedDirectiveArguments: TypeAlias = tuple[object, ...]
PreparedDirectiveResult: TypeAlias = Result[PreparedDirectiveArguments]


class RenderMode(enum.StrEnum):
    """Modes for rendering artifacts.

    Donna can render artifacts for different purposes, for example:

    - to be displayed to the agent when Donna is used via CLI.
    - to be used for execution by Donna itself.
    - to be used for analysis by Donna itself.

    In each mode Donna can produce different outputs.

    For example, it can output CLI commands in view/execute mode,
    tool specifications in tool mode, special markup in analyze mode, etc.
    """

    view = "view"
    execute = "execute"
    analysis = "analysis"


class DirectiveEffect(enum.StrEnum):
    transition = "transition"


class DirectiveAnalysis(BaseEntity):
    """Facts reported by one directive, in the order they appear in its output."""

    transitions: list[SectionId] = pydantic.Field(default_factory=list)
    variable_references: list[VariableName] = pydantic.Field(default_factory=list)
    included_path: ProjectPathId | None = None
    resolved_path: str | None = None

    @property
    def effects(self) -> frozenset[DirectiveEffect]:
        return frozenset({DirectiveEffect.transition}) if self.transitions else frozenset()


class DirectivePlaceholder(str):
    """Preserve analysis markers and unresolved task variables through filter chains."""

    __slots__ = ("analysis_marker",)
    analysis_marker: str | None

    def __new__(cls, value: str, *, analysis_marker: str | None = None) -> Self:
        # A resolved path still serves as a path in Jinja expressions and nested calls.
        instance = super().__new__(cls, value)
        instance.analysis_marker = analysis_marker
        return instance

    def __str__(self) -> str:
        # Jinja applies str() to each macro fragment before concatenating them.
        return self

    def __getitem__(self, key: SupportsIndex | slice[SupportsIndex | None]) -> str:
        if self.analysis_marker is not None:
            return super().__getitem__(key)
        return self

    def __call__(self, *args: object, **kwargs: object) -> Self:
        """Preserve calls on unresolved attributes such as a date's isoformat()."""
        return self

    def __getattr__(self, name: str) -> "DirectivePlaceholder":
        """Keep references such as a date’s .day visible until the value is available."""
        if name.startswith("__"):
            raise AttributeError(name)
        return self


class ArtifactRenderContext(BaseEntity):
    primary_mode: RenderMode
    current_task: Task | None = None
    current_work_unit: WorkUnit | None = None


RENDER_CONTEXT_VIEW = ArtifactRenderContext(primary_mode=RenderMode.view)


class Directive(BaseEntity, ABC):
    """Render a template call and report its effects during workflow analysis.

    Expose an instance in an importable module and call its dotted path in a Jinja expression.
    """

    def apply_directive(  # noqa: E704
        self,
        context: DirectiveContext,
        *argv: object,
        **kwargs: object,
    ) -> Result[object]:
        render_mode = context.render_context.primary_mode
        arguments_result = self._prepare_arguments(context, *argv, **kwargs)
        if arguments_result.is_err():
            return arguments_result

        argv = arguments_result.unwrap()

        match render_mode:
            case RenderMode.view:
                return self.render_view(context, *argv)
            case RenderMode.execute:
                return self.render_execute(context, *argv)
            case RenderMode.analysis:
                analysis = self.render_analyze(context, *argv)
                if analysis.is_err():
                    return analysis
                # Keep marker delimiters inside path values separate from the enclosing marker.
                data = analysis.unwrap()
                payload = data.model_dump_json(exclude_defaults=True).replace("$", r"\u0024")
                marker = f"$$donna {payload} donna$$"
                if data.resolved_path is not None:
                    return Ok(DirectivePlaceholder(data.resolved_path, analysis_marker=marker))
                return Ok(DirectivePlaceholder(marker))
            case _:
                assert_never(render_mode)

    def _prepare_arguments(
        self,
        context: DirectiveContext,
        *argv: object,
        **kwargs: object,
    ) -> PreparedDirectiveResult:
        return Ok(argv)

    @abstractmethod
    def render_view(  # noqa: E704
        self,
        context: DirectiveContext,
        *argv: object,
    ) -> Result[object]: ...

    def render_execute(
        self,
        context: DirectiveContext,
        *argv: object,
    ) -> Result[object]:
        return self.render_view(context, *argv)

    def render_analyze(
        self,
        context: DirectiveContext,
        *argv: object,
    ) -> Result[DirectiveAnalysis]:
        """Report the directive's contributions to workflow validation.

        Include every destination and referenced variable in one DirectiveAnalysis.
        The renderer serializes it and derives effects from the reported data.
        """
        return Ok(DirectiveAnalysis())

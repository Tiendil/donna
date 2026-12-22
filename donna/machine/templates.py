from __future__ import annotations

import enum
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, TypeAlias, assert_never

from llm_tool_cli.core.entities import BaseEntity
from llm_tool_cli.core.result import Ok, Result

from donna.machine.primitives import Primitive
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


class VariablePlaceholder(str):
    """Keep the text of an unresolved task variable intact through filter chains."""

    __slots__ = ()


class ArtifactRenderContext(BaseEntity):
    primary_mode: RenderMode
    current_task: Task | None = None
    current_work_unit: WorkUnit | None = None


RENDER_CONTEXT_VIEW = ArtifactRenderContext(primary_mode=RenderMode.view)


class Directive(Primitive, ABC):
    analyze_id: str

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
                return self.render_analyze(context, *argv)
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
    ) -> Result[object]:
        parts = [str(arg) for arg in argv]
        arguments = " ".join(parts)

        if arguments:
            return Ok(f"$$donna {self.analyze_id} {arguments} donna$$")

        return Ok(f"$$donna {self.analyze_id} donna$$")

import pytest
from llm_tool_cli.core.errors import InvalidIdentifierFormat

from donna.machine.templates import DirectiveAnalysis, RenderMode
from donna.machine.tests import make
from donna.primitives.directives.goto import GoTo, GoToInvalidArguments


class TestGoTo:
    def test_prepare_arguments__requires_one_argument(self) -> None:
        result = GoTo()._prepare_arguments(make.directive_context())

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, GoToInvalidArguments)
        assert error.provided_count == 0

    def test_prepare_arguments__accepts_a_local_section_id(self) -> None:
        result = GoTo()._prepare_arguments(make.directive_context(), "next")

        assert result.unwrap() == (make.SECONDARY_SECTION_ID,)

    def test_prepare_arguments__rejects_padded_section_id(self) -> None:
        result = GoTo()._prepare_arguments(make.directive_context(), " next ")

        [error] = result.unwrap_err()
        assert isinstance(error, InvalidIdentifierFormat)
        assert error.id_type == "SectionId"
        assert error.value == " next "

    @pytest.mark.parametrize("mode", [RenderMode.view, RenderMode.execute])
    def test_render_view__renders_only_local_id_without_workspace(self, mode: RenderMode) -> None:
        result = GoTo().apply_directive(make.directive_context(render_mode=mode), "next")

        assert result.unwrap() == "next"

    def test_render_analyze__records_the_local_destination(self) -> None:
        context = make.directive_context(render_mode=RenderMode.analysis)
        result = GoTo().render_analyze(context, make.SECONDARY_SECTION_ID)

        assert result.unwrap() == DirectiveAnalysis(transitions=[make.SECONDARY_SECTION_ID])

    def test_apply_directive__serializes_the_prepared_destination(self) -> None:
        context = make.directive_context(render_mode=RenderMode.analysis)

        assert GoTo().apply_directive(context, "next").unwrap() == '$$donna {"transitions":["next"]} donna$$'

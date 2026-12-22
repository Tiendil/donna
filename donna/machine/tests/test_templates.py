from llm_tool_cli.core.result import Err, Ok, Result

from donna.domain.ids import VariableName
from donna.machine import errors as machine_errors
from donna.machine.templates import Directive, DirectiveAnalysis, DirectiveEffect, DirectivePlaceholder, RenderMode
from donna.machine.templates_context import DirectiveContext
from donna.machine.tests import make


class _Directive(Directive):
    def render_view(self, context: DirectiveContext, *argv: object) -> Result[object]:
        return Ok({"mode": context.render_context.primary_mode, "argv": argv})


class _PreparingDirective(_Directive):
    def _prepare_arguments(
        self, context: DirectiveContext, *argv: object, **kwargs: object
    ) -> Result[tuple[object, ...]]:
        return Ok(("prepared", *argv, kwargs["extra"]))


class _FailingDirective(_Directive):
    def _prepare_arguments(
        self, context: DirectiveContext, *argv: object, **kwargs: object
    ) -> Result[tuple[object, ...]]:
        return Err([machine_errors.PrimitiveInvalidImportPath(import_path="bad")])


class TestDirectiveAnalysis:
    def test_effects__data_references_have_no_transition_effect(self) -> None:
        analysis = DirectiveAnalysis(variable_references=[VariableName("source")])

        assert analysis.effects == frozenset()

    def test_effects__reports_a_transition_even_when_combined_with_other_data(self) -> None:
        analysis = DirectiveAnalysis(
            transitions=[make.SECONDARY_SECTION_ID], variable_references=[VariableName("source")]
        )

        assert analysis.effects == frozenset({DirectiveEffect.transition})


class TestDirectivePlaceholder:
    def test_str__retains_the_placeholder_for_jinja(self) -> None:
        marker = DirectivePlaceholder('$$donna {"transitions":["done"]} donna$$')

        assert isinstance(str(marker), DirectivePlaceholder)
        assert str(marker) == marker

    def test_getitem__keeps_the_unresolved_variable_for_indexing_and_slicing(self) -> None:
        marker = DirectivePlaceholder('$$donna {"variable_references":["topic"]} donna$$')

        assert marker[0] == marker
        assert marker[1:3] == marker

    def test_getitem__keeps_resolved_paths_usable_as_strings(self) -> None:
        path = DirectivePlaceholder("@/file", analysis_marker='$$donna {"resolved_path":"@/file"} donna$$')

        assert path[0] == "@"
        assert path[2:] == "file"

    def test_call__keeps_the_unresolved_variable_for_a_date_method(self) -> None:
        marker = DirectivePlaceholder('$$donna {"variable_references":["deadline"]} donna$$')

        assert marker.isoformat() == marker

    def test_getattr__keeps_a_date_attribute_bound_to_the_task_variable(self) -> None:
        marker = DirectivePlaceholder('$$donna {"variable_references":["deadline"]} donna$$')

        assert marker.day is marker

    def test_getattr__rejects_unknown_special_attributes(self) -> None:
        marker = DirectivePlaceholder('$$donna {"variable_references":["deadline"]} donna$$')

        assert not hasattr(marker, "__missing__")


class TestDirective:
    def test_apply_directive__renders_view_mode(self) -> None:
        result = _Directive().apply_directive(make.directive_context(render_mode=RenderMode.view), "value")

        assert result.is_ok()
        assert result.unwrap() == {"mode": RenderMode.view, "argv": ("value",)}

    def test_apply_directive__renders_execute_mode_with_view_default(self) -> None:
        result = _Directive().apply_directive(make.directive_context(render_mode=RenderMode.execute), "value")

        assert result.is_ok()
        assert result.unwrap() == {"mode": RenderMode.execute, "argv": ("value",)}

    def test_apply_directive__renders_analysis_mode(self) -> None:
        result = _Directive().apply_directive(make.directive_context(render_mode=RenderMode.analysis), "a", 2)

        marker = result.unwrap()
        assert isinstance(marker, DirectivePlaceholder)
        assert marker == "$$donna {} donna$$"

    def test_apply_directive__uses_prepared_arguments(self) -> None:
        result = _PreparingDirective().apply_directive(make.directive_context(), "value", extra="tail")

        assert result.is_ok()
        assert result.unwrap() == {"mode": RenderMode.view, "argv": ("prepared", "value", "tail")}

    def test_apply_directive__returns_argument_preparation_error(self) -> None:
        result = _FailingDirective().apply_directive(make.directive_context())

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], machine_errors.PrimitiveInvalidImportPath)

    def test_render_analyze__default_reports_no_metadata(self) -> None:
        result = _Directive().render_analyze(make.directive_context(render_mode=RenderMode.analysis))

        assert result.unwrap() == DirectiveAnalysis()

import pytest
from llm_tool_cli.core.errors import InvalidIdentifierFormat

from donna.domain.ids import VariableName
from donna.machine.templates import DirectiveAnalysis, RenderMode
from donna.machine.tests import make
from donna.primitives.directives.task_variable import (
    TaskVariable,
    TaskVariableInvalidArguments,
    TaskVariableInvalidNameType,
    TaskVariableTaskContextMissing,
)


class TestTaskVariable:
    def test_prepare_arguments__requires_one_argument(self) -> None:
        result = TaskVariable()._prepare_arguments(make.directive_context())

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, TaskVariableInvalidArguments)
        assert error.provided_count == 0

    def test_prepare_arguments__rejects_extra_keyword_argument(self) -> None:
        directive = TaskVariable()

        result = directive._prepare_arguments(make.directive_context(), "answer", extra="other")

        assert result.is_err()
        [error] = result.unwrap_err()
        assert isinstance(error, TaskVariableInvalidArguments)
        assert error.provided_count == 2

    def test_prepare_arguments__rejects_non_string_variable_name(self) -> None:
        result = TaskVariable()._prepare_arguments(make.directive_context(), 42)

        assert result.is_err()
        [error] = result.unwrap_err()
        assert isinstance(error, TaskVariableInvalidNameType)
        assert error.actual_type == "int"

    def test_prepare_arguments__accepts_valid_variable_name(self) -> None:
        result = TaskVariable()._prepare_arguments(make.directive_context(), "_review_1-v2.0")

        assert result.is_ok()
        assert result.unwrap() == ("_review_1-v2.0",)

    @pytest.mark.parametrize("name", [" answer ", "42"])
    def test_prepare_arguments__rejects_invalid_variable_name(self, name: str) -> None:
        result = TaskVariable()._prepare_arguments(make.directive_context(), name)

        assert result.is_err()
        [error] = result.unwrap_err()
        assert isinstance(error, InvalidIdentifierFormat)
        assert error.id_type == "VariableName"
        assert error.value == name

    def test_render_analyze__records_the_reference_without_a_task(self) -> None:
        name = VariableName("_review_1-v2.0")

        result = TaskVariable().render_analyze(make.directive_context(render_mode=RenderMode.analysis), name)

        assert result.unwrap() == DirectiveAnalysis(variable_references=[name])

    def test_render_view__describes_deferred_variable_substitution(self) -> None:
        result = TaskVariable().render_view(make.directive_context(), "answer")

        assert result.is_ok()
        content = result.unwrap()
        assert isinstance(content, str)
        assert "will place a value" in content
        assert "answer" in content

    def test_render_execute__preserves_whitespace_in_values(self) -> None:
        task = make.task().replace(variables=make.variables(answer="other", Answer="  yes\n"))
        context = make.directive_context(render_mode=RenderMode.execute, current_task=task)
        directive = TaskVariable()

        args = directive._prepare_arguments(context, "Answer").unwrap()

        assert directive.render_execute(context, *args).unwrap() == "  yes\n"

    def test_render_execute__returns_native_value_from_current_task(self) -> None:
        current_task = make.task().replace(variables=make.variables(answer=42))

        result = TaskVariable().render_execute(
            make.directive_context(render_mode=RenderMode.execute, current_task=current_task),
            "answer",
        )

        assert result.is_ok()
        assert result.unwrap() == 42

    def test_render_execute__reads_visit_and_workflow_values(self) -> None:
        task = make.task().replace(variables=make.variables(repository="team/project"))
        unit = make.work_unit(variables=make.variables(message="  fix this\n", empty=""))
        context = make.directive_context(render_mode=RenderMode.execute, current_task=task, current_work_unit=unit)
        directive = TaskVariable()

        assert directive.render_execute(context, "message").unwrap() == "  fix this\n"
        assert directive.render_execute(context, "empty").unwrap() == ""
        assert directive.render_execute(context, "repository").unwrap() == "team/project"

    def test_render_execute__looks_up_visit_then_current_task(self) -> None:
        context = make.directive_context(
            render_mode=RenderMode.execute,
            current_work_unit=make.work_unit(variables=make.variables(message="")),
            current_task=make.task().replace(variables=make.variables(message="old", answer=0)),
        )
        directive = TaskVariable()

        assert directive.render_execute(context, "message").unwrap() == ""
        assert directive.render_execute(context, "answer").unwrap() == 0
        assert "variable 'extra'" in str(directive.render_execute(context, "extra").unwrap())

    def test_render_execute__only_visit_values_are_available_without_task_context(self) -> None:
        context = make.directive_context(
            render_mode=RenderMode.execute, current_work_unit=make.work_unit(variables=make.variables(message="hello"))
        )
        directive = TaskVariable()

        assert directive.render_execute(context, "message").unwrap() == "hello"
        [error] = directive.render_execute(context, "answer").unwrap_err()
        assert isinstance(error, TaskVariableTaskContextMissing)

    def test_render_execute__reports_missing_task_context(self) -> None:
        context = make.directive_context(render_mode=RenderMode.execute)
        result = TaskVariable().render_execute(context, "answer")

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], TaskVariableTaskContextMissing)

    def test_render_execute__renders_warning_for_missing_variable(self) -> None:
        result = TaskVariable().render_execute(
            make.directive_context(render_mode=RenderMode.execute, current_task=make.task()),
            "answer",
        )

        assert result.is_ok()
        content = result.unwrap()
        assert isinstance(content, str)
        assert "variable 'answer' does not found" in content

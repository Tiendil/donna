import pytest

from donna.domain.errors import InvalidIdentifierFormat
from donna.machine.tests import make as machine_make
from donna.primitives.directives.task_variable import (
    TaskVariable,
    TaskVariableInvalidArguments,
    TaskVariableInvalidNameType,
    TaskVariableTaskContextMissing,
)
from donna.primitives.tests import make


class TestTaskVariable:
    def test_prepare_arguments__requires_one_argument(self) -> None:
        result = TaskVariable(analyze_id="task_variable")._prepare_arguments(make.template_context())

        assert result.is_err()
        error = result.unwrap_err()[0]
        assert isinstance(error, TaskVariableInvalidArguments)
        assert error.provided_count == 0

    def test_prepare_arguments__rejects_extra_keyword_argument(self) -> None:
        directive = TaskVariable(analyze_id="task_variable")

        result = directive._prepare_arguments(make.template_context(), "answer", extra="other")

        assert result.is_err()
        [error] = result.unwrap_err()
        assert isinstance(error, TaskVariableInvalidArguments)
        assert error.provided_count == 2

    def test_prepare_arguments__rejects_non_string_variable_name(self) -> None:
        result = TaskVariable(analyze_id="task_variable")._prepare_arguments(make.template_context(), 42)

        assert result.is_err()
        [error] = result.unwrap_err()
        assert isinstance(error, TaskVariableInvalidNameType)
        assert error.actual_type == "int"

    def test_prepare_arguments__accepts_valid_variable_name(self) -> None:
        result = TaskVariable(analyze_id="task_variable")._prepare_arguments(make.template_context(), "_review_1-v2.0")

        assert result.is_ok()
        assert result.unwrap() == ("_review_1-v2.0",)

    @pytest.mark.parametrize("name", [" answer ", "42"])
    def test_prepare_arguments__rejects_invalid_variable_name(self, name: str) -> None:
        result = TaskVariable(analyze_id="task_variable")._prepare_arguments(make.template_context(), name)

        assert result.is_err()
        [error] = result.unwrap_err()
        assert isinstance(error, InvalidIdentifierFormat)
        assert error.id_type == "VariableName"
        assert error.value == name

    def test_render_view__describes_deferred_variable_substitution(self) -> None:
        result = TaskVariable(analyze_id="task_variable").render_view(make.template_context(), "answer")

        assert result.is_ok()
        content = result.unwrap()
        assert isinstance(content, str)
        assert "will place a value" in content
        assert "answer" in content

    def test_render_execute__returns_value_from_task_context_mapping(self) -> None:
        result = TaskVariable(analyze_id="task_variable").render_execute(
            make.template_context(task_context={"answer": 42}),
            "answer",
        )

        assert result.is_ok()
        assert result.unwrap() == 42

    def test_render_execute__preserves_whitespace_in_values(self) -> None:
        context = make.template_context(task_context={"answer": "other", "Answer": "  yes\n"})
        directive = TaskVariable(analyze_id="task_variable")

        args = directive._prepare_arguments(context, "Answer").unwrap()

        assert directive.render_execute(context, *args).unwrap() == "  yes\n"

    def test_render_execute__returns_value_from_current_task_context(self) -> None:
        current_task = type("CurrentTask", (), {"context": {"answer": "yes"}})()

        result = TaskVariable(analyze_id="task_variable").render_execute(
            make.template_context(current_task=current_task),
            "answer",
        )

        assert result.is_ok()
        assert result.unwrap() == "yes"

    def test_render_execute__reads_visit_and_workflow_values(self) -> None:
        task = machine_make.task().replace(context={"repository": "team/project"})
        unit = machine_make.work_unit(context={"message": "  fix this\n", "empty": ""})
        context = make.template_context(current_task=task, current_work_unit=unit)
        directive = TaskVariable(analyze_id="task_variable")

        assert directive.render_execute(context, "message").unwrap() == "  fix this\n"
        assert directive.render_execute(context, "empty").unwrap() == ""
        assert directive.render_execute(context, "repository").unwrap() == "team/project"

    def test_render_execute__looks_up_visit_then_current_task_and_ignores_fallback_mapping(self) -> None:
        context = make.template_context(
            current_work_unit=machine_make.work_unit(context={"message": ""}),
            current_task=machine_make.task().replace(context={"message": "old", "answer": 0}),
            task_context={"answer": 42, "extra": "fallback"},
        )
        directive = TaskVariable(analyze_id="task_variable")

        assert directive.render_execute(context, "message").unwrap() == ""
        assert directive.render_execute(context, "answer").unwrap() == 0
        assert "variable 'extra'" in str(directive.render_execute(context, "extra").unwrap())

    def test_render_execute__only_visit_values_are_available_without_task_context(self) -> None:
        context = make.template_context(current_work_unit=machine_make.work_unit(context={"message": "hello"}))
        directive = TaskVariable(analyze_id="task_variable")

        assert directive.render_execute(context, "message").unwrap() == "hello"
        [error] = directive.render_execute(context, "answer").unwrap_err()
        assert isinstance(error, TaskVariableTaskContextMissing)

    def test_render_execute__reports_missing_task_context(self) -> None:
        result = TaskVariable(analyze_id="task_variable").render_execute(make.template_context(), "answer")

        assert result.is_err()
        assert isinstance(result.unwrap_err()[0], TaskVariableTaskContextMissing)

    def test_render_execute__renders_warning_for_missing_variable(self) -> None:
        result = TaskVariable(analyze_id="task_variable").render_execute(
            make.template_context(task_context={}),
            "answer",
        )

        assert result.is_ok()
        content = result.unwrap()
        assert isinstance(content, str)
        assert "variable 'answer' does not found" in content

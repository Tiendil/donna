import pytest
from llm_tool_cli.core.entities import BaseEntity
from pydantic import ValidationError

from donna.domain.ids import SectionId, VariableName
from donna.machine.calls import ChildOutput, OperationCall, QuotedOperationCall, QuotedWorkflowCall, WorkflowCall


class _Calls(BaseEntity):
    child: QuotedWorkflowCall
    next: QuotedOperationCall


class TestChildOutput:
    def test_str__qualifies_the_output_name_as_in_the_quoted_call(self) -> None:
        assert str(ChildOutput(name=VariableName("report"))) == "child:report"


class TestParseCall:
    @pytest.mark.parametrize("value", [42, "", "()", "review", "review(", "review()extra"])
    def test_requires_a_target_and_a_parenthesized_argument_list(self, value: object) -> None:
        with pytest.raises(ValidationError) as caught:
            _Calls.model_validate({"child": value, "next": value})

        assert {error["loc"] for error in caught.value.errors()} == {("child",), ("next",)}

    def test_rejects_tables_in_quoted_fields(self) -> None:
        with pytest.raises(ValidationError) as caught:
            _Calls.model_validate(
                {
                    "child": {"path": "./child.donna.md", "inputs_from": {}},
                    "next": {"id": "review", "inputs_from": {}},
                }
            )

        assert {error["loc"] for error in caught.value.errors()} == {("child",), ("next",)}


class TestParseArguments:
    def test_accepts_multiline_arguments_with_whitespace_reused_sources_and_a_trailing_comma(self) -> None:
        arguments = "(\n    text = report-1.0,\n    copy=report-1.0,\n)"

        calls = _Calls.model_validate({"child": f"./child.donna.md{arguments}", "next": f"review{arguments}"})

        assert (
            calls.child.inputs_from
            == calls.next.inputs_from
            == {
                VariableName("text"): VariableName("report-1.0"),
                VariableName("copy"): VariableName("report-1.0"),
            }
        )

    @pytest.mark.parametrize(
        "arguments",
        [
            ",",
            "text",
            "=text",
            "bad name=source",
            "text=",
            "text==source",
            "text=source,,copy=source",
            "text=source, text=other",
            "text=source, text=source",
            "text=source copy=source",
        ],
    )
    def test_rejects_malformed_and_duplicate_arguments(self, arguments: str) -> None:
        with pytest.raises(ValidationError) as caught:
            _Calls.model_validate({"child": "./child.donna.md()", "next": f"review({arguments})"})

        [error] = caught.value.errors()
        assert error["loc"] == ("next",)


class TestParseSource:
    def test_distinguishes_child_outputs_from_variables_in_both_kinds_of_call(self) -> None:
        calls = _Calls.model_validate(
            {
                "child": "./child.donna.md(prior=report, updated=child:report)",
                "next": "review(prior=report, updated=child:report)",
            }
        )

        assert (
            calls.child.inputs_from
            == calls.next.inputs_from
            == {
                VariableName("prior"): VariableName("report"),
                VariableName("updated"): ChildOutput(name=VariableName("report")),
            }
        )

    @pytest.mark.parametrize(
        "source", ["child:", "child:child:x", "next:report", "'literal'", "42", "other()", "a + b"]
    )
    def test_rejects_invalid_sources(self, source: str) -> None:
        with pytest.raises(ValidationError) as caught:
            _Calls.model_validate({"child": "./child.donna.md()", "next": f"review(text={source})"})

        [error] = caught.value.errors()
        assert error["loc"] == ("next",)


class TestParseOperationCall:
    @pytest.mark.parametrize("call", ["review-1.0()", " review-1.0 (  ) "])
    def test_parses_an_empty_operation_call(self, call: str) -> None:
        calls = _Calls.model_validate({"child": "./child.donna.md()", "next": call})

        assert calls.next == OperationCall(id=SectionId("review-1.0"), inputs_from={})

    def test_rejects_an_invalid_section_id(self) -> None:
        with pytest.raises(ValidationError) as caught:
            _Calls.model_validate({"child": "./child.donna.md()", "next": "42()"})

        [error] = caught.value.errors()
        assert error["loc"] == ("next",)


class TestParseWorkflowCall:
    def test_keeps_delimiters_in_the_child_path(self) -> None:
        path = "./tasks (A,B=x)/child.donna.md"

        calls = _Calls.model_validate({"child": f"{path}(title=draft)", "next": "review()"})

        assert calls.child == WorkflowCall(path=path, inputs_from={VariableName("title"): VariableName("draft")})

    def test_rejects_a_path_with_embedded_nul(self) -> None:
        with pytest.raises(ValidationError) as caught:
            _Calls.model_validate({"child": "child\x00.donna.md()", "next": "review()"})

        [error] = caught.value.errors()
        assert error["loc"] == ("child",)
        assert "NUL" in error["msg"]


class TestOperationCall:
    def test_model_validate_json__keeps_child_outputs_distinct_in_a_saved_call(self) -> None:
        saved = {"id": "review", "inputs_from": {"prior": "report", "updated": {"name": "report"}}}
        call = OperationCall.model_validate(saved)

        restored = OperationCall.model_validate_json(call.model_dump_json())

        assert restored == call
        assert restored.model_dump(mode="json") == saved
        assert restored.inputs_from[VariableName("prior")] == VariableName("report")
        assert restored.inputs_from[VariableName("updated")] == ChildOutput(name=VariableName("report"))

    @pytest.mark.parametrize(
        "invalid",
        [
            {"id": "review"},
            {"inputs_from": {}},
            {"id": "review", "inputs_from": {}, "extra": 1},
            {"id": "review", "inputs_from": ["report"]},
            {"id": "review", "inputs_from": {" bad": "report"}},
            {"id": "review", "inputs_from": {"message": "bad "}},
        ],
    )
    def test_model_validate__rejects_invalid_saved_calls(self, invalid: dict[str, object]) -> None:
        with pytest.raises(ValidationError):
            OperationCall.model_validate(invalid)

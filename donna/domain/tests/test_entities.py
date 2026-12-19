import json
from decimal import Decimal

import pydantic
import pytest
from llm_tool_cli.core.errors import EnvironmentErrors, FieldValidationError
from llm_tool_cli.core.result import Err, Ok, Result

from donna.domain.entities import VariableDeclaration, VariableType, VariableTypeName
from donna.domain.errors import InvalidVariableDefault, InvalidVariableText
from donna.domain.variable_types import BUILTIN_TYPES, IntegerType, StringType


class TestVariableTypeName:
    def test_pydantic_validation__preserves_custom_name_in_diagnostic(self) -> None:
        error = InvalidVariableText.model_validate({"variable_type": "priority", "expected": "an issue priority"})

        assert isinstance(error.variable_type, VariableTypeName)
        payload = error.model_dump_json()
        assert json.loads(payload)["variable_type"] == "priority"

        restored = InvalidVariableText.model_validate_json(payload)
        assert isinstance(restored.variable_type, VariableTypeName)
        assert restored.variable_type == VariableTypeName("priority")


class _TagsType(VariableType[tuple[str, ...]]):
    __slots__ = ("defaults", "errors")
    name = VariableTypeName("tags")

    def __init__(self) -> None:
        self.defaults: list[object] = []
        self.errors: EnvironmentErrors = [
            InvalidVariableDefault(variable_type=self.name, expected="a string"),
            InvalidVariableDefault(variable_type=self.name, expected="at least one tag"),
        ]

    def parse_default(self, value: object) -> Result[tuple[str, ...]]:
        self.defaults.append(value)
        if not isinstance(value, str):
            return Err(self.errors)
        return self.parse_text(value)

    def parse_text(self, text: str) -> Result[tuple[str, ...]]:
        return Ok(tuple(text.split(",")))

    def format_text(self, value: tuple[str, ...]) -> str:
        return ",".join(value)


class TestVariableDeclaration:
    def test_parse_default__skips_omitted_default(self) -> None:
        tags = _TagsType()

        declaration = VariableDeclaration(type=tags)

        assert declaration.default is None
        assert tags.defaults == []

    def test_parse_default__parses_custom_default_once(self) -> None:
        tags = _TagsType()

        declaration = VariableDeclaration[tuple[str, ...]].model_validate(
            {"type": tags, "description": "Review tags", "default": "docs,code"}
        )

        assert tags.defaults == ["docs,code"]
        assert declaration.default == ("docs", "code")
        assert declaration.description == "Review tags"

    def test_parse_default__preserves_decimal_precision(self) -> None:
        decimal_type = BUILTIN_TYPES[VariableTypeName("decimal")]

        declaration = VariableDeclaration[Decimal].model_validate({"type": decimal_type, "default": "12.3400"})

        assert declaration.type is decimal_type
        assert declaration.default is not None
        assert declaration.default.as_tuple() == Decimal("12.3400").as_tuple()

    def test_parse_default__keeps_integer_zero(self) -> None:
        assert VariableDeclaration(type=IntegerType(), default=0).default == 0

    def test_parse_default__keeps_empty_string(self) -> None:
        assert VariableDeclaration(type=StringType(), default="").default == ""

    @pytest.mark.parametrize("value", [None, False, "42"])
    def test_parse_default__preserves_invalid_default_diagnostic(self, value: object) -> None:
        with pytest.raises(pydantic.ValidationError) as caught:
            VariableDeclaration[int].model_validate({"type": IntegerType(), "default": value})

        [detail] = caught.value.errors()
        assert detail["loc"] == ("default",)
        failure = detail["ctx"]["error"]
        assert isinstance(failure, FieldValidationError)
        assert isinstance(failure.diagnostic, InvalidVariableDefault)
        assert failure.diagnostic.variable_type == VariableTypeName("integer")

    def test_parse_default__preserves_all_diagnostics(self) -> None:
        tags = _TagsType()

        with pytest.raises(pydantic.ValidationError) as caught:
            VariableDeclaration(type=tags, default=None)

        details = caught.value.errors()
        assert [detail["loc"] for detail in details] == [("default",), ("default",)]
        failures = [detail["ctx"]["error"] for detail in details]
        assert all(isinstance(failure, FieldValidationError) for failure in failures)
        assert [failure.diagnostic for failure in failures] == tags.errors

    @pytest.mark.parametrize("data", [{"default": "text"}, {"type": "string", "default": "text"}])
    def test_parse_default__requires_resolved_type(self, data: dict[str, object]) -> None:
        with pytest.raises(pydantic.ValidationError) as caught:
            VariableDeclaration[str].model_validate(data)

        [detail] = caught.value.errors()
        assert detail["loc"] == ("type",)

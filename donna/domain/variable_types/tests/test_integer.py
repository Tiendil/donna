import pytest

from donna.domain.entities import VariableTypeName
from donna.domain.errors import InvalidVariableDefault, InvalidVariableText
from donna.domain.variable_types import IntegerType


class TestIntegerType:
    @pytest.mark.parametrize("value", [0, -42, 2**64 + 1])
    def test_parse_default__accepts_integer(self, value: int) -> None:
        assert IntegerType().parse_default(value).unwrap() == value

    @pytest.mark.parametrize("value", [None, True, 42.0, "42"])
    def test_parse_default__rejects_non_integer(self, value: object) -> None:
        [error] = IntegerType().parse_default(value).unwrap_err()

        assert isinstance(error, InvalidVariableDefault)
        assert error.variable_type == VariableTypeName("integer")

    @pytest.mark.parametrize(
        ("text", "expected"), [(" \t+0051\r\n", 51), ("-42", -42), ("-0", 0), ("9007199254740993", 9007199254740993)]
    )
    def test_parse_text__accepts_signed_digits(self, text: str, expected: int) -> None:
        parsed = IntegerType().parse_text(text).unwrap()

        assert isinstance(parsed, int)
        assert parsed == expected

    def test_parse_text__accepts_more_than_4300_digits(self) -> None:
        assert IntegerType().parse_text("1" + "0" * 5000).unwrap() == 10**5000

    @pytest.mark.parametrize("text", ["", " \t", "+", "--1", "3.0", "1e2", "0x10", "1_2", "1 2", "+ 1"])
    def test_parse_text__rejects_invalid_integer(self, text: str) -> None:
        [error] = IntegerType().parse_text(text).unwrap_err()

        assert isinstance(error, InvalidVariableText)
        assert error.variable_type == VariableTypeName("integer")

    @pytest.mark.parametrize(("value", "expected"), [(0, "0"), (-12, "-12"), (51, "51")])
    def test_format_text__uses_decimal_digits(self, value: int, expected: str) -> None:
        assert IntegerType().format_text(value) == expected

    def test_format_text__preserves_more_than_4300_digits(self) -> None:
        assert IntegerType().format_text(10**5000) == "1" + "0" * 5000

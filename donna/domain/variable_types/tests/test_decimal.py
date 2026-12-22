from decimal import Decimal, InvalidOperation, localcontext

import pytest

from donna.domain.entities import VariableTypeName
from donna.domain.errors import InvalidVariableDefault, InvalidVariableText
from donna.domain.variable_types import DecimalType
from donna.domain.variable_types.decimal import _parse_decimal


class TestParseDecimal:
    def test_preserves_scale_when_exponent_is_signed(self) -> None:
        value = _parse_decimal(" 1.2300e+2 ")

        assert value is not None
        assert value.as_tuple() == Decimal("123.00").as_tuple()

    @pytest.mark.parametrize("trap", [True, False])
    def test_rejects_unrepresentable_exponent(self, trap: bool) -> None:
        with localcontext() as context:
            context.traps[InvalidOperation] = trap
            assert _parse_decimal("1e9999999999999999999999999") is None


class TestDecimalType:
    @pytest.mark.parametrize(
        ("value", "expected"), [(9007199254740993, "9007199254740993"), (" 12.3400\n", "12.3400")]
    )
    def test_parse_default__preserves_precision(self, value: object, expected: str) -> None:
        parsed = DecimalType().parse_default(value).unwrap()

        assert parsed.as_tuple() == Decimal(expected).as_tuple()

    @pytest.mark.parametrize("value", [None, True, 12.34, "1_000", "nan", "  "])
    def test_parse_default__rejects_invalid_decimal(self, value: object) -> None:
        [error] = DecimalType().parse_default(value).unwrap_err()

        assert isinstance(error, InvalidVariableDefault)
        assert error.variable_type == VariableTypeName("decimal")

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (" \t+12.3400\r\n", "12.3400"),
            ("-.50", "-0.50"),
            ("1.", "1"),
            ("1.2300e6", "1.2300E+6"),
            ("-0E-5", "-0.00000"),
            ("123456789012345678901234567890.1200", "123456789012345678901234567890.1200"),
        ],
    )
    def test_parse_text__preserves_precision(self, text: str, expected: str) -> None:
        parsed = DecimalType().parse_text(text).unwrap()

        assert parsed.as_tuple() == Decimal(expected).as_tuple()

    @pytest.mark.parametrize(
        "text", ["", " \t", ".", "e1", "1e", "1e-", "1_2", "1 2", "1,2", "nan", "sNaN", "inf", "-Infinity"]
    )
    def test_parse_text__rejects_invalid_or_non_finite_number(self, text: str) -> None:
        [error] = DecimalType().parse_text(text).unwrap_err()

        assert isinstance(error, InvalidVariableText)
        assert error.variable_type == VariableTypeName("decimal")

    @pytest.mark.parametrize(("value", "expected"), [("12.3400", "12.3400"), ("1.2300e6", "1.2300E+6")])
    def test_format_text__uses_decimal_str(self, value: str, expected: str) -> None:
        assert DecimalType().format_text(Decimal(value)) == expected

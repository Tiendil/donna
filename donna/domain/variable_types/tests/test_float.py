import math

import pytest

from donna.domain.entities import VariableTypeName
from donna.domain.errors import InvalidVariableDefault, InvalidVariableText
from donna.domain.variable_types import FloatType


class TestFloatType:
    @pytest.mark.parametrize("value", [51, 0.125])
    def test_parse_default__accepts_finite_number(self, value: float) -> None:
        parsed = FloatType().parse_default(value).unwrap()

        assert isinstance(parsed, float)
        assert parsed == value

    @pytest.mark.parametrize("value", [None, False, "1.25", math.inf, -math.inf, math.nan, 10**400])
    def test_parse_default__rejects_invalid_number(self, value: object) -> None:
        [error] = FloatType().parse_default(value).unwrap_err()

        assert isinstance(error, InvalidVariableDefault)
        assert error.variable_type == VariableTypeName("float")

    @pytest.mark.parametrize(
        ("text", "expected"), [(" \t+0051\r\n", 51.0), ("-.5", -0.5), ("1.", 1.0), ("2e-2", 0.02), ("1.5E+3", 1500.0)]
    )
    def test_parse_text__accepts_finite_number(self, text: str, expected: float) -> None:
        parsed = FloatType().parse_text(text).unwrap()

        assert isinstance(parsed, float)
        assert parsed == expected

    def test_parse_text__preserves_negative_zero(self) -> None:
        parsed = FloatType().parse_text("-0").unwrap()

        assert parsed == 0
        assert math.copysign(1, parsed) == -1

    @pytest.mark.parametrize(
        "text", ["", " \t", ".", "e1", "1e", "1E+", "1_2", "1 2", "1,2", "1e400", "nan", "+inf", "-Infinity"]
    )
    def test_parse_text__rejects_invalid_or_non_finite_number(self, text: str) -> None:
        [error] = FloatType().parse_text(text).unwrap_err()

        assert isinstance(error, InvalidVariableText)
        assert error.variable_type == VariableTypeName("float")

    @pytest.mark.parametrize(("value", "expected"), [(51.0, "51.0"), (-0.0, "-0.0"), (1e-7, "1e-07")])
    def test_format_text__uses_float_repr(self, value: float, expected: str) -> None:
        assert FloatType().format_text(value) == expected

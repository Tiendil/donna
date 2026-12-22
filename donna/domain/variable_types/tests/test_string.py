import pytest

from donna.domain.entities import VariableTypeName
from donna.domain.errors import InvalidVariableDefault
from donna.domain.variable_types import StringType


class TestStringType:
    @pytest.mark.parametrize("value", ["", "  hello \n"])
    def test_parse_default__preserves_text(self, value: str) -> None:
        assert StringType().parse_default(value).unwrap() == value

    @pytest.mark.parametrize("value", [None, False, 0, 1.0, b"text"])
    def test_parse_default__rejects_non_string(self, value: object) -> None:
        [error] = StringType().parse_default(value).unwrap_err()

        assert isinstance(error, InvalidVariableDefault)
        assert error.variable_type == VariableTypeName("string")

    @pytest.mark.parametrize("text", ["", " \t ", "  42\r\none\ntwo\r", "a=\x00b"])
    def test_parse_text__preserves_every_character(self, text: str) -> None:
        assert StringType().parse_text(text).unwrap() == text

    @pytest.mark.parametrize("value", ["", "  text \r\n"])
    def test_format_text__preserves_every_character(self, value: str) -> None:
        assert StringType().format_text(value) == value

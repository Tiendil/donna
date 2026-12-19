import re
from decimal import Decimal, InvalidOperation

from llm_tool_cli.core.result import Err, Ok, Result

from donna.domain.entities import VariableType, VariableTypeName
from donna.domain.errors import InvalidVariableDefault, InvalidVariableText

_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _parse_decimal(text: str) -> Decimal | None:
    """Return None if the text cannot represent a finite decimal number."""
    text = text.strip()
    if not _NUMBER.fullmatch(text):
        return None

    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


class DecimalType(VariableType[Decimal]):
    __slots__ = ()
    name = VariableTypeName("decimal")

    def parse_default(self, value: object) -> Result[Decimal]:
        if type(value) is int:
            return Ok(Decimal(value))
        if isinstance(value, str):
            number = _parse_decimal(value)
            if number is not None:
                return Ok(number)
        return Err([InvalidVariableDefault(variable_type=self.name, expected="an integer or quoted decimal number")])

    def parse_text(self, text: str) -> Result[Decimal]:
        number = _parse_decimal(text)
        if number is None:
            return Err([InvalidVariableText(variable_type=self.name, expected="a finite decimal number")])
        return Ok(number)

    def format_text(self, value: Decimal) -> str:
        return str(value).upper()

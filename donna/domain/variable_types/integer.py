import re
from decimal import Decimal

from llm_tool_cli.core.result import Err, Ok, Result

from donna.domain.entities import VariableType, VariableTypeName
from donna.domain.errors import InvalidVariableDefault, InvalidVariableText


class IntegerType(VariableType[int]):
    __slots__ = ()
    name = VariableTypeName("integer")

    def parse_default(self, value: object) -> Result[int]:
        if type(value) is not int:
            return Err([InvalidVariableDefault(variable_type=self.name, expected="an integer without quotes")])
        return Ok(value)

    def parse_text(self, text: str) -> Result[int]:
        text = text.strip()
        if not re.fullmatch(r"[+-]?[0-9]+", text):
            return Err([InvalidVariableText(variable_type=self.name, expected="decimal digits with an optional sign")])
        # Decimal keeps both conversions independent of Python's integer string digit limit.
        return Ok(int(Decimal(text)))

    def format_text(self, value: int) -> str:
        return str(Decimal(value))

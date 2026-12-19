import math

from llm_tool_cli.core.result import Err, Ok, Result

from donna.domain.entities import VariableType, VariableTypeName
from donna.domain.errors import InvalidVariableDefault, InvalidVariableText
from donna.domain.variable_types.decimal import _NUMBER


class FloatType(VariableType[float]):
    __slots__ = ()
    name = VariableTypeName("float")

    def parse_default(self, value: object) -> Result[float]:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            try:
                number = float(value)
            except OverflowError as exc:
                error = InvalidVariableDefault(variable_type=self.name, expected="a finite number")
                return Err([error.with_cause(exc)])
            if math.isfinite(number):
                return Ok(number)
        return Err([InvalidVariableDefault(variable_type=self.name, expected="a finite number")])

    def parse_text(self, text: str) -> Result[float]:
        text = text.strip()
        if _NUMBER.fullmatch(text):
            number = float(text)
            if math.isfinite(number):
                return Ok(number)
        return Err([InvalidVariableText(variable_type=self.name, expected="a finite number")])

    def format_text(self, value: float) -> str:
        return repr(value)

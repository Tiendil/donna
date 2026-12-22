from llm_tool_cli.core.result import Err, Ok, Result

from donna.domain.entities import VariableType, VariableTypeName
from donna.domain.errors import InvalidVariableDefault


class StringType(VariableType[str]):
    __slots__ = ()
    name = VariableTypeName("string")

    def parse_default(self, value: object) -> Result[str]:
        if not isinstance(value, str):
            return Err([InvalidVariableDefault(variable_type=self.name, expected="a string")])
        return Ok(value)

    def parse_text(self, text: str) -> Result[str]:
        return Ok(text)

    def format_text(self, value: str) -> str:
        return value

import re
from datetime import date

from llm_tool_cli.core.result import Err, Ok, Result

from donna.domain.entities import VariableType, VariableTypeName
from donna.domain.errors import InvalidVariableDefault, InvalidVariableText
from donna.domain.variable_types.datetime import _DATE, _parse_timestamp


def _parse_date(value: object) -> date | None:
    if type(value) is date:
        return value
    if isinstance(value, str) and re.fullmatch(_DATE, text := value.strip()):
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    timestamp = _parse_timestamp(value)
    return timestamp.date() if timestamp is not None else None


class DateType(VariableType[date]):
    __slots__ = ()
    name = VariableTypeName("date")
    _expected = "a date in YYYY-MM-DD format or a Unix timestamp in seconds"

    def parse_default(self, value: object) -> Result[date]:
        parsed = _parse_date(value)
        if parsed is None:
            return Err([InvalidVariableDefault(variable_type=self.name, expected=self._expected)])
        return Ok(parsed)

    def parse_text(self, text: str) -> Result[date]:
        parsed = _parse_date(text)
        if parsed is None:
            return Err([InvalidVariableText(variable_type=self.name, expected=self._expected)])
        return Ok(parsed)

    def format_text(self, value: date) -> str:
        return value.isoformat()

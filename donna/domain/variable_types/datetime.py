import math
import re
from datetime import UTC, datetime, timedelta, timezone
from decimal import ROUND_FLOOR, Context, Decimal, InvalidOperation, localcontext

from llm_tool_cli.core.result import Err, Ok, Result

from donna.domain.entities import VariableType, VariableTypeName
from donna.domain.errors import InvalidVariableDefault, InvalidVariableText
from donna.domain.variable_types.decimal import _parse_decimal

_DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
_TIME = r"[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?"
_OFFSET = r"Z|[+-](?:[01][0-9]|2[0-3]):?[0-5][0-9]"
_DATETIME = re.compile(rf"{_DATE}[T ]{_TIME}(?:{_OFFSET})?")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _parse_timestamp(value: object) -> datetime | None:
    """Return the UTC instant, or None for invalid or out-of-range Unix seconds."""
    if isinstance(value, str):
        seconds = _parse_decimal(value)
        if seconds is None:
            return None
    elif type(value) is int:
        seconds = Decimal(value)
    elif isinstance(value, float) and math.isfinite(value):
        seconds = Decimal(str(value))
    else:
        return None

    try:
        # Floor before scaling so even a long fraction just before a boundary stays earlier.
        with localcontext(Context(rounding=ROUND_FLOOR)):
            microseconds = seconds.quantize(Decimal("0.000001")).scaleb(6)
        return _EPOCH + timedelta(microseconds=int(microseconds))
    except (InvalidOperation, OverflowError):
        return None


def _parse_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and _DATETIME.fullmatch(text := value.strip()):
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            return None
    return _parse_timestamp(value)


class DateTimeType(VariableType[datetime]):
    """Store the calendar date, time to microseconds and optional UTC offset.

    Session reloads use a fixed offset for aware datetimes. ISO text omits
    Python's zone name and fold flag.
    """

    __slots__ = ()
    name = VariableTypeName("datetime")
    _expected = "a date and time such as 2026-12-17T09:30:00+01:00 or a Unix timestamp in seconds"

    def parse_default(self, value: object) -> Result[datetime]:
        parsed = _parse_datetime(value)
        if parsed is None:
            return Err([InvalidVariableDefault(variable_type=self.name, expected=self._expected)])
        return Ok(parsed)

    def parse_text(self, text: str) -> Result[datetime]:
        parsed = _parse_datetime(text)
        if parsed is None:
            return Err([InvalidVariableText(variable_type=self.name, expected=self._expected)])
        return Ok(parsed)

    def format_text(self, value: datetime) -> str:
        return value.isoformat()

    def deserialize(self, text: str) -> Result[datetime]:
        # Native datetimes may have offsets with seconds, outside the external input grammar.
        try:
            value = datetime.fromisoformat(text)

            # fromisoformat treats offsets smaller than a second as UTC.
            fraction = re.search(r"([+-])00:00:00\.([0-9]{6})$", text)
            if fraction:
                microseconds = int(fraction[1] + fraction[2])
                value = value.replace(tzinfo=timezone(timedelta(microseconds=microseconds)))
        except ValueError:
            value = None
        if value is None or value.isoformat() != text:
            return Err([InvalidVariableText(variable_type=self.name, expected="a stored ISO datetime")])
        return Ok(value)

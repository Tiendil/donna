import math
from datetime import date, datetime

import pytest

from donna.domain.entities import VariableTypeName
from donna.domain.errors import InvalidVariableDefault, InvalidVariableText
from donna.domain.variable_types import DateType
from donna.domain.variable_types.date import _parse_date


class TestParseDate:
    def test_treats_digits_without_hyphens_as_unix_seconds(self) -> None:
        assert _parse_date("20261217") == date(1970, 8, 23)

    def test_rejects_native_datetime_even_at_midnight(self) -> None:
        assert _parse_date(datetime(2026, 12, 17)) is None


class TestDateType:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (date(2024, 2, 29), date(2024, 2, 29)),
            (" 2026-12-17\n", date(2026, 12, 17)),
            ("-0.0000001", date(1969, 12, 31)),
            (86400, date(1970, 1, 2)),
            (-0.5, date(1969, 12, 31)),
        ],
    )
    def test_parse_default__accepts_calendar_date_or_timestamp(self, value: object, expected: date) -> None:
        assert DateType().parse_default(value).unwrap() == expected

    @pytest.mark.parametrize("value", [None, False, "2026-02-29", math.nan, math.inf, 253402300800])
    def test_parse_default__rejects_invalid_date(self, value: object) -> None:
        [error] = DateType().parse_default(value).unwrap_err()

        assert isinstance(error, InvalidVariableDefault)
        assert error.variable_type == VariableTypeName("date")

    def test_parse_text__accepts_calendar_date(self) -> None:
        assert DateType().parse_text(" \t2024-02-29\r\n").unwrap() == date(2024, 2, 29)

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (" -0.0000001\n", date(1969, 12, 31)),
            ("86399.999999999999999999999999999999", date(1970, 1, 1)),
            ("-62135596800", date.min),
            ("253402300799.9999999", date.max),
        ],
    )
    def test_parse_text__uses_utc_day_of_timestamp(self, text: str, expected: date) -> None:
        assert DateType().parse_text(text).unwrap() == expected

    @pytest.mark.parametrize(
        "text",
        [
            "",
            " \t",
            "2026-02-29",
            "2026-2-01",
            "2026-W51-4",
            "2026-12-17T00:00",
            "1_000",
            "1 2",
            "inf",
            "nan",
            "-62135596800.0000001",
            "253402300800",
        ],
    )
    def test_parse_text__rejects_invalid_date_or_timestamp(self, text: str) -> None:
        [error] = DateType().parse_text(text).unwrap_err()

        assert isinstance(error, InvalidVariableText)
        assert error.variable_type == VariableTypeName("date")

    def test_format_text__uses_iso_calendar_date(self) -> None:
        assert DateType().format_text(date(1, 2, 3)) == "0001-02-03"

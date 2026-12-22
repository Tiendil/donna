import math
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import localcontext

import pytest

from donna.domain.entities import VariableTypeName
from donna.domain.errors import InvalidVariableDefault, InvalidVariableText
from donna.domain.variable_types import DateTimeType
from donna.domain.variable_types.datetime import _parse_datetime, _parse_timestamp


class TestParseTimestamp:
    def test_floors_before_day_boundary_independently_of_decimal_precision(self) -> None:
        with localcontext() as context:
            context.prec = 3
            value = _parse_timestamp("86399.999999999999999999999999999999")

        assert value == datetime(1970, 1, 1, 23, 59, 59, 999999, tzinfo=UTC)

    @pytest.mark.parametrize("value", [10**400, "1e1000", "-62135596800.0000001", "253402300800"])
    def test_rejects_out_of_range_timestamp(self, value: object) -> None:
        assert _parse_timestamp(value) is None


class TestParseDatetime:
    def test_treats_digits_without_hyphens_as_unix_seconds(self) -> None:
        assert _parse_datetime("20261217") == datetime(1970, 8, 23, 12, 6, 57, tzinfo=UTC)

    def test_rejects_offset_with_invalid_minutes(self) -> None:
        assert _parse_datetime("2026-12-17T09:30+01:60") is None


class TestDateTimeType:
    @pytest.mark.parametrize(
        "offset", [timedelta(seconds=30), timedelta(microseconds=-1), timedelta(microseconds=123456)]
    )
    def test_deserialize__preserves_offsets_with_seconds(self, offset: timedelta) -> None:
        rule = DateTimeType()
        value = datetime(2024, 2, 29, tzinfo=timezone(offset))

        restored = rule.deserialize(rule.serialize(value)).unwrap()

        assert restored.isoformat() == value.isoformat()

    @pytest.mark.parametrize("text", ["invalid", "2024-02-29"])
    def test_deserialize__reports_invalid_datetime(self, text: str) -> None:
        [error] = DateTimeType().deserialize(text).unwrap_err()

        assert isinstance(error, InvalidVariableText)
        assert error.variable_type == DateTimeType.name

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (datetime(2026, 12, 17, 9, 30), "2026-12-17T09:30:00"),
            (datetime(2026, 12, 17, tzinfo=timezone(timedelta(hours=1))), "2026-12-17T00:00:00+01:00"),
            (" 2026-12-17 09:30Z\n", "2026-12-17T09:30:00+00:00"),
            ("-0.0000001", "1969-12-31T23:59:59.999999+00:00"),
            (0, "1970-01-01T00:00:00+00:00"),
            (0.5, "1970-01-01T00:00:00.500000+00:00"),
        ],
    )
    def test_parse_default__accepts_calendar_datetime_or_timestamp(self, value: object, expected: str) -> None:
        parsed = DateTimeType().parse_default(value).unwrap()

        assert parsed.isoformat() == expected

    @pytest.mark.parametrize(
        "value", [None, True, date(2026, 12, 17), "2026-12-17", math.nan, -math.inf, -62135596801]
    )
    def test_parse_default__rejects_invalid_datetime(self, value: object) -> None:
        [error] = DateTimeType().parse_default(value).unwrap_err()

        assert isinstance(error, InvalidVariableDefault)
        assert error.variable_type == VariableTypeName("datetime")

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (" 2026-12-17 09:30\r\n", "2026-12-17T09:30:00"),
            ("2026-12-17T09:30:00Z", "2026-12-17T09:30:00+00:00"),
            ("2026-12-17 09:30:00+0100", "2026-12-17T09:30:00+01:00"),
            ("2026-12-17T09:30:00.125+01:00", "2026-12-17T09:30:00.125000+01:00"),
            ("2026-12-17T09:30-03:30", "2026-12-17T09:30:00-03:30"),
            ("2026-12-17T09:30:59.9999999", "2026-12-17T09:30:59.999999"),
        ],
    )
    def test_parse_text__preserves_calendar_time_and_offset(self, text: str, expected: str) -> None:
        parsed = DateTimeType().parse_text(text).unwrap()

        assert parsed.isoformat() == expected

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (" 0.5\n", datetime(1970, 1, 1, 0, 0, 0, 500000, tzinfo=UTC)),
            ("-0.0000001", datetime(1969, 12, 31, 23, 59, 59, 999999, tzinfo=UTC)),
            ("-62135596800", datetime.min.replace(tzinfo=UTC)),
            ("253402300799.9999999", datetime.max.replace(tzinfo=UTC)),
        ],
    )
    def test_parse_text__floors_timestamp_to_utc_microsecond(self, text: str, expected: datetime) -> None:
        parsed = DateTimeType().parse_text(text).unwrap()

        assert parsed == expected
        assert parsed.tzinfo == UTC

    @pytest.mark.parametrize(
        "text",
        [
            "",
            " \t",
            "2026-12-17",
            "2026-02-29T09:30",
            "2026-12-17X09:30",
            "2026-12-17  09:30",
            "2026-12-17T0930",
            "2026-12-17T24:00",
            "2026-12-17T09:30.5",
            "2026-12-17T09:30:60",
            "2026-12-17T09:30:00,125",
            "2026-12-17T09:30+01",
            "2026-12-17T09:30+24:00",
            "1_000",
            "1 2",
            "inf",
            "nan",
            "1e10000",
        ],
    )
    def test_parse_text__rejects_invalid_datetime_or_timestamp(self, text: str) -> None:
        [error] = DateTimeType().parse_text(text).unwrap_err()

        assert isinstance(error, InvalidVariableText)
        assert error.variable_type == VariableTypeName("datetime")

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (datetime(2026, 12, 17, 9, 30), "2026-12-17T09:30:00"),
            (datetime(2026, 12, 17, tzinfo=timezone(timedelta(hours=1))), "2026-12-17T00:00:00+01:00"),
            (datetime(1970, 1, 1, microsecond=500000, tzinfo=UTC), "1970-01-01T00:00:00.500000+00:00"),
        ],
    )
    def test_format_text__uses_iso_datetime(self, value: datetime, expected: str) -> None:
        assert DateTimeType().format_text(value) == expected

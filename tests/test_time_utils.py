"""E8.3 strict calendar utilities; no database or network required."""

from datetime import UTC, datetime

import pytest

from mta_project.time_utils import (
    compare_calendar_times,
    format_calendar_time,
    nonregressing_time,
    normalize_calendar_time,
    parse_calendar_time,
    server_received_at,
    to_db_time,
)


@pytest.mark.parametrize("value", [
    "2026-12-06T09:00:00Z",
    "2026-12-06T12:00:00+03:00",
    "2026-12-06T04:00:00-05:00",
    "2026-12-06t09:00:00z",
    "2026-12-06 09:00:00,0000000Z",
])
def test_e83_equivalent_instants(value):
    assert normalize_calendar_time(value) == "2026-12-06T09:00:00.000000Z"


@pytest.mark.parametrize("value", [
    "", "2026-12-06", "2026-12-06T09:00:00",
    "2026-02-30T09:00:00Z", "2026-12-06T24:00:00Z",
    "2026-12-06T09:00:60Z", "2026-12-06T09:00:00.0000001Z",
    "2026-12-06T09:00:00+00:60", "2026-12-06T09:00:00+24:00",
    "2026-12-06T09:00:00Z ",
])
def test_e83_invalid_calendar(value):
    with pytest.raises(ValueError):
        normalize_calendar_time(value)


@pytest.mark.parametrize("value", [0, False, 1.5])
def test_e83_nontext_calendar(value):
    with pytest.raises(TypeError):
        normalize_calendar_time(value)


def test_e83_unknown_and_naive():
    assert normalize_calendar_time(None) is None
    with pytest.raises(ValueError):
        format_calendar_time(datetime(2026, 12, 6))


def test_e83_early_year_and_day_boundary():
    assert normalize_calendar_time("0001-01-01T00:00:00Z") == "0001-01-01T00:00:00.000000Z"
    assert normalize_calendar_time("2026-12-06T01:00:00+03:00") == "2026-12-05T22:00:00.000000Z"
    with pytest.raises(OverflowError):
        parse_calendar_time("0001-01-01T00:00:00+01:00")


@pytest.mark.parametrize(("left", "right", "expected"), [
    ("2026-12-06T12:00:00+03:00", "2026-12-06T09:00:00Z", 0),
    ("2026-12-06T12:00:00+03:00", "2026-12-06T10:00:00Z", -1),
    ("2026-12-06T09:00:00.000001Z", "2026-12-06T09:00:00Z", 1),
    (None, "2026-12-06T09:00:00Z", None),
    ("2026-12-06T09:00:00Z", None, None),
    (None, None, None),
])
def test_e83_compare(left, right, expected):
    assert compare_calendar_times(left, right) == expected


@pytest.mark.parametrize(("previous", "expected"), [
    (None, "2026-12-06T09:00:00.000000Z"),
    ("2026-12-06T08:00:00Z", "2026-12-06T09:00:00.000000Z"),
    ("2026-12-06T12:00:00+03:00", "2026-12-06T09:00:00.000000Z"),
    ("2026-12-06T10:00:00Z", "2026-12-06T10:00:00.000000Z"),
])
def test_e83_nonregressing(previous, expected):
    assert nonregressing_time(previous, "2026-12-06T09:00:00Z") == expected


def test_e83_invalid_not_hidden_by_null():
    with pytest.raises(ValueError):
        compare_calendar_times(None, "invalid")
    with pytest.raises(ValueError):
        nonregressing_time("invalid", "2026-12-06T09:00:00Z")


def test_e83_server_clock():
    before = datetime.now(UTC)
    value = server_received_at()
    after = datetime.now(UTC)
    assert before <= parse_calendar_time(value) <= after
    assert normalize_calendar_time(value) == value

@pytest.mark.parametrize("year", [1, 999, 1000, 2026, 9999])
def test_e8_f02_fixed_width_legacy_formatter(year):
    value = datetime(year, 1, 1, tzinfo=UTC)
    assert to_db_time(value) == f"{year:04d}-01-01T00:00:00.000000Z"

from __future__ import annotations

import pytest

from app.domain.types import cast_value, has_leading_zero, is_ambiguous_date, is_empty_value
from app.schemas.requests import ColumnType


def test_is_empty_value():
    assert is_empty_value(None, set())
    assert is_empty_value("", set())
    assert is_empty_value("   \t ", set())
    assert is_empty_value(" AB ", {"AB"})
    assert not is_empty_value("0", {"AB"})
    assert not is_empty_value("ab", {"AB"})


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("0078", 78),
        ("-12", -12),
        (" +42 ", 42),
        ("0", 0),
    ],
)
def test_cast_integer_valid(raw, expected):
    ok, val = cast_value(raw, ColumnType.integer)
    assert ok and val == expected


@pytest.mark.parametrize("raw", ["12.5", "1,000", "abc", "12a", ""])
def test_cast_integer_invalid(raw):
    ok, _ = cast_value(raw, ColumnType.integer)
    assert not ok


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("78.5", 78.5),
        (".5", 0.5),
        ("100", 100.0),
        ("-0.25", -0.25),
        ("10.", 10.0),
    ],
)
def test_cast_decimal_valid(raw, expected):
    ok, val = cast_value(raw, ColumnType.decimal)
    assert ok and val == pytest.approx(expected)


@pytest.mark.parametrize("raw", ["1,000.5", "NaN", "inf", "abc", "."])
def test_cast_decimal_invalid(raw):
    ok, _ = cast_value(raw, ColumnType.decimal)
    assert not ok


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("y", True),
        ("YES", True),
        ("true", True),
        ("T", True),
        ("1", True),
        ("n", False),
        ("No", False),
        ("FALSE", False),
        ("f", False),
        ("0", False),
    ],
)
def test_cast_boolean_valid(raw, expected):
    ok, val = cast_value(raw, ColumnType.boolean)
    assert ok and val is expected


def test_cast_boolean_invalid():
    assert not cast_value("maybe", ColumnType.boolean)[0]
    assert not cast_value("2", ColumnType.boolean)[0]


@pytest.mark.parametrize(
    "raw,fmt,expected",
    [
        ("15/06/2026", "DD/MM/YYYY", "2026-06-15"),
        ("06/15/2026", "MM/DD/YYYY", "2026-06-15"),
        ("15-06-2026", "DD-MM-YYYY", "2026-06-15"),
        ("06-15-2026", "MM-DD-YYYY", "2026-06-15"),
        ("2026-06-15", "YYYY-MM-DD", "2026-06-15"),
        ("05-Jul-2026", "DD-Mon-YYYY", "2026-07-05"),
    ],
)
def test_cast_date_valid(raw, fmt, expected):
    ok, val = cast_value(raw, ColumnType.date, fmt)
    assert ok and val == expected


@pytest.mark.parametrize(
    "raw,fmt",
    [
        ("5/6/2026", "DD/MM/YYYY"),
        ("29/02/2025", "DD/MM/YYYY"),
        ("31/04/2026", "DD/MM/YYYY"),
        ("2026-06-15", "DD-MM-YYYY"),
    ],
)
def test_cast_date_invalid(raw, fmt):
    ok, _ = cast_value(raw, ColumnType.date, fmt)
    assert not ok


def test_leading_zeros():
    assert has_leading_zero("000123")
    assert has_leading_zero("07.5")
    assert has_leading_zero("-01")
    assert not has_leading_zero("0")
    assert not has_leading_zero("0.5")
    assert not has_leading_zero("-0.5")
    assert not has_leading_zero("123")


def test_ambiguous_dates():
    assert is_ambiguous_date("05/06/2026", "DD/MM/YYYY")
    assert is_ambiguous_date("05/05/2026", "DD/MM/YYYY")
    assert not is_ambiguous_date("15/06/2026", "DD/MM/YYYY")
    assert not is_ambiguous_date("2026-06-05", "YYYY-MM-DD")

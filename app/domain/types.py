from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.schemas.requests import ColumnType

INTEGER_RE = re.compile(r"^[+-]?\d+$")
DECIMAL_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
LEADING_ZERO_RE = re.compile(r"^[+-]?0\d")

DATE_FORMAT_SPECS: dict[str, tuple[re.Pattern[str], str]] = {
    "DD/MM/YYYY": (re.compile(r"^\d{2}/\d{2}/\d{4}$"), "%d/%m/%Y"),
    "MM/DD/YYYY": (re.compile(r"^\d{2}/\d{2}/\d{4}$"), "%m/%d/%Y"),
    "DD-MM-YYYY": (re.compile(r"^\d{2}-\d{2}-\d{4}$"), "%d-%m-%Y"),
    "MM-DD-YYYY": (re.compile(r"^\d{2}-\d{2}-\d{4}$"), "%m-%d-%Y"),
    "YYYY-MM-DD": (re.compile(r"^\d{4}-\d{2}-\d{2}$"), "%Y-%m-%d"),
    "DD-Mon-YYYY": (re.compile(r"^\d{2}-[A-Za-z]{3}-\d{4}$"), "%d-%b-%Y"),
}

SWAPPED_DATE_FORMATS: dict[str, str] = {
    "DD/MM/YYYY": "MM/DD/YYYY",
    "MM/DD/YYYY": "DD/MM/YYYY",
    "DD-MM-YYYY": "MM-DD-YYYY",
    "MM-DD-YYYY": "DD-MM-YYYY",
}

BOOL_TRUE = frozenset({"y", "yes", "true", "t", "1"})
BOOL_FALSE = frozenset({"n", "no", "false", "f", "0"})


def is_empty_value(raw_val: Any, empty_values: set[str] | frozenset[str] | list[str]) -> bool:
    """Return True if raw_val is missing, whitespace-only, or in empty_values after trimming."""
    if raw_val is None:
        return True
    trimmed = str(raw_val).strip()
    if trimmed == "":
        return True
    return trimmed in empty_values


def parse_date_exact(trimmed_val: str, fmt: str) -> date | None:
    """Parse a trimmed date string strictly according to one of the 6 allowed formats."""
    spec = DATE_FORMAT_SPECS.get(fmt)
    if spec is None:
        return None
    pattern, strptime_fmt = spec
    if not pattern.match(trimmed_val):
        return None
    try:
        return datetime.strptime(trimmed_val, strptime_fmt).date()
    except ValueError:
        return None


def cast_value(
    raw_val: str,
    col_type: ColumnType,
    date_format: str | None = None,
) -> tuple[bool, Any]:
    """Cast a non-empty raw string to the target ColumnType.

    Returns (success, typed_value). For JSON clean tables, dates are returned as
    ISO YYYY-MM-DD strings and decimals as float/int-compatible numbers.
    """
    trimmed = str(raw_val).strip()

    if col_type == ColumnType.text:
        return True, trimmed

    if col_type == ColumnType.integer:
        if not INTEGER_RE.match(trimmed):
            return False, None
        return True, int(trimmed)

    if col_type == ColumnType.decimal:
        if not DECIMAL_RE.match(trimmed):
            return False, None
        try:
            dec = Decimal(trimmed)
        except InvalidOperation:
            return False, None
        if not dec.is_finite():
            return False, None
        return True, float(dec)

    if col_type == ColumnType.boolean:
        lower = trimmed.lower()
        if lower in BOOL_TRUE:
            return True, True
        if lower in BOOL_FALSE:
            return True, False
        return False, None

    if col_type == ColumnType.date:
        if not date_format:
            return False, None
        parsed = parse_date_exact(trimmed, date_format)
        if parsed is None:
            return False, None
        return True, parsed.isoformat()

    return False, None


def has_leading_zero(trimmed_val: str) -> bool:
    """Return True for numeric strings like '000123' or '07.5', but not '0' or '0.5'."""
    return bool(LEADING_ZERO_RE.match(trimmed_val))


def is_ambiguous_date(trimmed_val: str, fmt: str) -> bool:
    """Return True if a date valid under fmt is also valid with day and month swapped."""
    swapped = SWAPPED_DATE_FORMATS.get(fmt)
    if swapped is None:
        return False
    return parse_date_exact(trimmed_val, swapped) is not None

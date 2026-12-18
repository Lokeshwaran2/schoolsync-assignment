from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from app.domain.schema_diff import SchemaDiff
from app.domain.types import (
    SWAPPED_DATE_FORMATS,
    cast_value,
    has_leading_zero,
    is_ambiguous_date,
    is_empty_value,
)
from app.schemas.requests import ColumnSchema, ColumnType
from app.schemas.responses import CheckResult, SampleRow

MAX_SAMPLE_ROWS = 10
TYPE_CAST_MAX_FAILURE_RATE = 0.001
DATA_CHECK_NAMES = frozenset(
    {
        "column_exists",
        "type_cast",
        "not_empty",
        "id_present",
        "id_not_empty",
        "id_unique",
    }
)


def _make_check(
    check: str,
    column: str | None,
    passed: bool,
    checked: int,
    failed: int,
    sample_rows: list[SampleRow],
) -> CheckResult:
    failure_rate = (failed / checked) if checked > 0 else 0.0
    return CheckResult(
        check=check,  # type: ignore[arg-type]
        column=column,
        passed=passed,
        checked=checked,
        failed=failed,
        failure_rate=failure_rate,
        sample_rows=sample_rows,
    )


def validate_suggestion_against_rows(
    columns: list[ColumnSchema],
    rows: Sequence[tuple[str, int, dict[str, Any]]],
) -> list[CheckResult]:
    """Run all column-level and table-level checks against ordered raw rows.

    `rows` must be ordered by (source_file, source_row) ascending so that
    sample_rows and id_unique duplicate detection are deterministic.
    """
    checks: list[CheckResult] = []
    total_rows = len(rows)
    empty_sets = {col.source_name: frozenset(col.empty_values) for col in columns}

    for col in columns:
        name = col.source_name
        empty_set = empty_sets[name]

        # 1. column_exists
        exists = any(name in row_data for _, _, row_data in rows)
        checks.append(
            _make_check(
                check="column_exists",
                column=name,
                passed=exists,
                checked=1,
                failed=0 if exists else 1,
                sample_rows=[],
            )
        )

        # 2. type_cast (when type != text)
        if col.type != ColumnType.text:
            checked = 0
            failed = 0
            samples: list[SampleRow] = []
            for sfile, srow, row_data in rows:
                raw_val = row_data.get(name)
                if is_empty_value(raw_val, empty_set):
                    continue
                checked += 1
                ok, _ = cast_value(str(raw_val), col.type, col.format)
                if not ok:
                    failed += 1
                    if len(samples) < MAX_SAMPLE_ROWS:
                        samples.append(SampleRow(source_file=sfile, source_row=srow))
            rate = (failed / checked) if checked > 0 else 0.0
            checks.append(
                _make_check(
                    check="type_cast",
                    column=name,
                    passed=rate <= TYPE_CAST_MAX_FAILURE_RATE,
                    checked=checked,
                    failed=failed,
                    sample_rows=samples,
                )
            )

        # 3. leading_zeros (when type in integer, decimal)
        if col.type in (ColumnType.integer, ColumnType.decimal):
            checked = 0
            failed = 0
            samples = []
            for sfile, srow, row_data in rows:
                raw_val = row_data.get(name)
                if is_empty_value(raw_val, empty_set):
                    continue
                checked += 1
                if has_leading_zero(str(raw_val).strip()):
                    failed += 1
                    if len(samples) < MAX_SAMPLE_ROWS:
                        samples.append(SampleRow(source_file=sfile, source_row=srow))
            checks.append(
                _make_check(
                    check="leading_zeros",
                    column=name,
                    passed=failed == 0,
                    checked=checked,
                    failed=failed,
                    sample_rows=samples,
                )
            )

        # 4. date_ambiguous (when type == date and format is DD/MM, MM/DD, DD-MM, MM-DD)
        if col.type == ColumnType.date and col.format in SWAPPED_DATE_FORMATS:
            checked = 0
            failed = 0
            samples = []
            for sfile, srow, row_data in rows:
                raw_val = row_data.get(name)
                if is_empty_value(raw_val, empty_set):
                    continue
                trimmed = str(raw_val).strip()
                ok, _ = cast_value(trimmed, ColumnType.date, col.format)
                if not ok:
                    continue
                checked += 1
                if is_ambiguous_date(trimmed, col.format):
                    failed += 1
                    if len(samples) < MAX_SAMPLE_ROWS:
                        samples.append(SampleRow(source_file=sfile, source_row=srow))
            passed = not (checked > 0 and failed == checked)
            checks.append(
                _make_check(
                    check="date_ambiguous",
                    column=name,
                    passed=passed,
                    checked=checked,
                    failed=failed,
                    sample_rows=samples,
                )
            )

        # 5. not_empty (when can_be_empty is false)
        if not col.can_be_empty:
            failed = 0
            samples = []
            for sfile, srow, row_data in rows:
                raw_val = row_data.get(name)
                if is_empty_value(raw_val, empty_set):
                    failed += 1
                    if len(samples) < MAX_SAMPLE_ROWS:
                        samples.append(SampleRow(source_file=sfile, source_row=srow))
            checks.append(
                _make_check(
                    check="not_empty",
                    column=name,
                    passed=failed == 0,
                    checked=total_rows,
                    failed=failed,
                    sample_rows=samples,
                )
            )

    # Table-level checks
    id_cols = [col for col in columns if col.part_of_id]
    has_id = len(id_cols) > 0
    checks.append(
        _make_check(
            check="id_present",
            column=None,
            passed=has_id,
            checked=1,
            failed=0 if has_id else 1,
            sample_rows=[],
        )
    )

    if has_id:
        id_empty_failed = 0
        id_empty_samples: list[SampleRow] = []
        id_unique_checked = 0
        id_unique_failed = 0
        id_unique_samples: list[SampleRow] = []
        seen_ids: set[tuple[str, ...]] = set()

        for sfile, srow, row_data in rows:
            parts: list[str] = []
            any_empty = False
            for id_col in id_cols:
                raw_val = row_data.get(id_col.source_name)
                if is_empty_value(raw_val, empty_sets[id_col.source_name]):
                    any_empty = True
                    break
                parts.append(str(raw_val).strip())

            if any_empty:
                id_empty_failed += 1
                if len(id_empty_samples) < MAX_SAMPLE_ROWS:
                    id_empty_samples.append(SampleRow(source_file=sfile, source_row=srow))
            else:
                id_unique_checked += 1
                key = tuple(parts)
                if key in seen_ids:
                    id_unique_failed += 1
                    if len(id_unique_samples) < MAX_SAMPLE_ROWS:
                        id_unique_samples.append(SampleRow(source_file=sfile, source_row=srow))
                else:
                    seen_ids.add(key)

        checks.append(
            _make_check(
                check="id_not_empty",
                column=None,
                passed=id_empty_failed == 0,
                checked=total_rows,
                failed=id_empty_failed,
                sample_rows=id_empty_samples,
            )
        )
        checks.append(
            _make_check(
                check="id_unique",
                column=None,
                passed=id_unique_failed == 0,
                checked=id_unique_checked,
                failed=id_unique_failed,
                sample_rows=id_unique_samples,
            )
        )

    return checks


def decide_suggestion(
    checks: list[CheckResult],
    diff: SchemaDiff,
) -> Literal["approved", "needs_review", "rejected"]:
    """Compute suggestion decision from check results and schema diff."""
    for c in checks:
        if c.check == "column_exists" and not c.passed:
            return "rejected"
    if any(not c.passed for c in checks):
        return "needs_review"
    if diff.needs_human:
        return "needs_review"
    return "approved"


def data_checks_passed(checks: list[CheckResult]) -> bool:
    """Return True if all mandatory data checks pass (ignoring judgement checks)."""
    return all(c.passed for c in checks if c.check in DATA_CHECK_NAMES)

from __future__ import annotations

from app.domain.schema_diff import SchemaDiff
from app.domain.validation import (
    data_checks_passed,
    decide_suggestion,
    validate_suggestion_against_rows,
)
from app.schemas.requests import ChangeType, ColumnSchema, ColumnType, Meaning


def _col(
    name: str,
    meaning: Meaning,
    typ: ColumnType = ColumnType.text,
    fmt: str | None = None,
    empty: bool = False,
    pid: bool = False,
    empty_values: list[str] | None = None,
) -> ColumnSchema:
    return ColumnSchema(
        source_name=name,
        meaning=meaning,
        type=typ,
        format=fmt,
        can_be_empty=empty,
        part_of_id=pid,
        empty_values=empty_values or [],
    )


def test_missing_column_is_rejected():
    cols = [_col("Missing", Meaning.student_id, pid=True)]
    rows = [("a.csv", 1, {"Roll_No": "1"})]
    checks = validate_suggestion_against_rows(cols, rows)
    assert decide_suggestion(checks, SchemaDiff(ChangeType.first_version, False, {})) == "rejected"


def test_type_cast_threshold():
    cols = [
        _col("ID", Meaning.student_id, pid=True),
        _col("Marks", Meaning.marks, ColumnType.integer, empty=True),
    ]
    # 1 bad out of 1000 = 0.001 -> passes
    rows_ok = [("a.csv", i, {"ID": f"S{i}", "Marks": "AB" if i == 1 else str(i)}) for i in range(1, 1001)]
    checks_ok = validate_suggestion_against_rows(cols, rows_ok)
    assert decide_suggestion(checks_ok, SchemaDiff(ChangeType.first_version, False, {})) == "approved"

    # 2 bad out of 1000 = 0.002 -> needs_review
    rows_bad = [("a.csv", i, {"ID": f"S{i}", "Marks": "AB" if i <= 2 else str(i)}) for i in range(1, 1001)]
    checks_bad = validate_suggestion_against_rows(cols, rows_bad)
    assert decide_suggestion(checks_bad, SchemaDiff(ChangeType.first_version, False, {})) == "needs_review"
    assert not data_checks_passed(checks_bad)


def test_leading_zeros_needs_review_but_data_checks_pass():
    cols = [_col("Roll_No", Meaning.student_id, ColumnType.integer, pid=True)]
    rows = [("a.csv", 1, {"Roll_No": "000123"}), ("a.csv", 2, {"Roll_No": "000124"})]
    checks = validate_suggestion_against_rows(cols, rows)
    assert decide_suggestion(checks, SchemaDiff(ChangeType.first_version, False, {})) == "needs_review"
    assert data_checks_passed(checks)


def test_date_ambiguity():
    cols = [
        _col("ID", Meaning.student_id, pid=True),
        _col("Exam_Date", Meaning.exam_date, ColumnType.date, fmt="DD/MM/YYYY"),
    ]
    all_ambig = [("a.csv", 1, {"ID": "1", "Exam_Date": "05/06/2026"})]
    checks_fail = validate_suggestion_against_rows(cols, all_ambig)
    ambig_check = next(c for c in checks_fail if c.check == "date_ambiguous")
    assert not ambig_check.passed
    assert data_checks_passed(checks_fail)

    has_day_gt_12 = [
        ("a.csv", 1, {"ID": "1", "Exam_Date": "05/06/2026"}),
        ("a.csv", 2, {"ID": "2", "Exam_Date": "15/06/2026"}),
    ]
    checks_ok = validate_suggestion_against_rows(cols, has_day_gt_12)
    ambig_ok = next(c for c in checks_ok if c.check == "date_ambiguous")
    assert ambig_ok.passed


def test_composite_id_uniqueness():
    cols = [
        _col("Roll_No", Meaning.student_id, pid=True),
        _col("Section", Meaning.section, pid=True),
    ]
    rows = [
        ("a.csv", 1, {"Roll_No": "001", "Section": "A"}),
        ("a.csv", 2, {"Roll_No": "001", "Section": "B"}),
        ("a.csv", 3, {"Roll_No": "001", "Section": "A"}),
    ]
    checks = validate_suggestion_against_rows(cols, rows)
    dup = next(c for c in checks if c.check == "id_unique")
    assert not dup.passed and dup.failed == 1 and dup.checked == 3
    assert dup.sample_rows[0].source_row == 3

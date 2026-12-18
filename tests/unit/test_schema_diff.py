from __future__ import annotations

from app.domain.schema_diff import compare_schemas
from app.schemas.requests import ChangeType, ColumnSchema, ColumnType, Meaning


def _col(
    name: str,
    meaning: Meaning,
    typ: ColumnType = ColumnType.text,
    empty: bool = False,
    pid: bool = False,
) -> ColumnSchema:
    return ColumnSchema(
        source_name=name,
        meaning=meaning,
        type=typ,
        can_be_empty=empty,
        part_of_id=pid,
    )


def test_first_version():
    cols = [_col("Roll_No", Meaning.student_id, pid=True)]
    diff = compare_schemas(None, cols)
    assert diff.change_type == ChangeType.first_version
    assert not diff.needs_human


def test_identical_schema():
    cols = [_col("Roll_No", Meaning.student_id, pid=True)]
    diff = compare_schemas(cols, cols)
    assert diff.change_type is None
    assert not diff.needs_human


def test_column_added():
    prev = [_col("Roll_No", Meaning.student_id, pid=True)]
    nxt = [_col("Roll_No", Meaning.student_id, pid=True), _col("House", Meaning.house, empty=True)]
    diff = compare_schemas(prev, nxt)
    assert diff.change_type == ChangeType.column_added
    assert not diff.needs_human


def test_column_removed_required_needs_human():
    prev = [
        _col("Roll_No", Meaning.student_id, pid=True),
        _col("DOB", Meaning.date_of_birth, empty=False),
    ]
    nxt = [_col("Roll_No", Meaning.student_id, pid=True)]
    diff = compare_schemas(prev, nxt)
    assert diff.change_type == ChangeType.column_removed
    assert diff.needs_human


def test_column_removed_optional_auto():
    prev = [
        _col("Roll_No", Meaning.student_id, pid=True),
        _col("Remarks", Meaning.remarks, empty=True),
    ]
    nxt = [_col("Roll_No", Meaning.student_id, pid=True)]
    diff = compare_schemas(prev, nxt)
    assert diff.change_type == ChangeType.column_removed
    assert not diff.needs_human


def test_column_renamed_preserves_id():
    prev = [_col("Roll_No", Meaning.student_id, pid=True)]
    nxt = [_col("Admission_No", Meaning.student_id, pid=True)]
    diff = compare_schemas(prev, nxt)
    assert diff.change_type == ChangeType.column_renamed
    assert not diff.needs_human


def test_type_widened_int_to_decimal():
    prev = [_col("Roll_No", Meaning.student_id, pid=True), _col("Marks", Meaning.marks, ColumnType.integer)]
    nxt = [_col("Roll_No", Meaning.student_id, pid=True), _col("Marks", Meaning.marks, ColumnType.decimal)]
    diff = compare_schemas(prev, nxt)
    assert diff.change_type == ChangeType.type_widened
    assert not diff.needs_human


def test_type_narrowed_is_other_and_needs_human():
    prev = [_col("Roll_No", Meaning.student_id, pid=True), _col("Marks", Meaning.marks, ColumnType.decimal)]
    nxt = [_col("Roll_No", Meaning.student_id, pid=True), _col("Marks", Meaning.marks, ColumnType.integer)]
    diff = compare_schemas(prev, nxt)
    assert diff.change_type == ChangeType.other
    assert diff.needs_human

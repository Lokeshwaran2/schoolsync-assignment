from __future__ import annotations

from dataclasses import dataclass

from app.schemas.requests import ChangeType, ColumnSchema, ColumnType


def _col_signature(col: ColumnSchema) -> tuple:
    return (
        col.meaning,
        col.type,
        col.format,
        col.can_be_empty,
        col.part_of_id,
        tuple(col.empty_values),
    )


def schemas_identical(prev_cols: list[ColumnSchema], new_cols: list[ColumnSchema]) -> bool:
    """Return True if two column lists represent the exact same table design."""
    if len(prev_cols) != len(new_cols):
        return False
    prev_map = {c.source_name: _col_signature(c) for c in prev_cols}
    new_map = {c.source_name: _col_signature(c) for c in new_cols}
    return prev_map == new_map


@dataclass(frozen=True)
class SchemaDiff:
    change_type: ChangeType | None
    needs_human: bool
    summary: dict


def compare_schemas(
    prev_cols: list[ColumnSchema] | None,
    new_cols: list[ColumnSchema],
) -> SchemaDiff:
    """Compare a new schema against the previous version and determine ChangeType + human review need."""
    if prev_cols is None:
        return SchemaDiff(
            change_type=ChangeType.first_version,
            needs_human=False,
            summary={"reason": "first_version"},
        )

    if schemas_identical(prev_cols, new_cols):
        return SchemaDiff(
            change_type=None,
            needs_human=False,
            summary={"reason": "identical"},
        )

    prev_by_name = {c.source_name: c for c in prev_cols}
    new_by_name = {c.source_name: c for c in new_cols}

    added = [c for c in new_cols if c.source_name not in prev_by_name]
    removed = [c for c in prev_cols if c.source_name not in new_by_name]
    common_names = prev_by_name.keys() & new_by_name.keys()

    common_unchanged = all(
        _col_signature(prev_by_name[name]) == _col_signature(new_by_name[name])
        for name in common_names
    )

    change_type = ChangeType.other
    if added and not removed and common_unchanged:
        change_type = ChangeType.column_added
    elif removed and not added and common_unchanged:
        change_type = ChangeType.column_removed
    elif len(added) == 1 and len(removed) == 1 and common_unchanged:
        if added[0].meaning == removed[0].meaning and added[0].type == removed[0].type:
            change_type = ChangeType.column_renamed
    elif not added and not removed:
        all_widened_or_same = True
        saw_widen = False
        for name in common_names:
            p = prev_by_name[name]
            n = new_by_name[name]
            if _col_signature(p) == _col_signature(n):
                continue
            if (
                p.type == ColumnType.integer
                and n.type == ColumnType.decimal
                and p.meaning == n.meaning
                and p.format == n.format
                and p.can_be_empty == n.can_be_empty
                and p.part_of_id == n.part_of_id
                and tuple(p.empty_values) == tuple(n.empty_values)
            ):
                saw_widen = True
            else:
                all_widened_or_same = False
                break
        if all_widened_or_same and saw_widen:
            change_type = ChangeType.type_widened

    # Determine whether a human must approve this change
    needs_human = False
    if change_type == ChangeType.other:
        needs_human = True
    elif change_type != ChangeType.column_renamed and any(not c.can_be_empty for c in removed):
        needs_human = True
    else:
        prev_ids = {c.source_name for c in prev_cols if c.part_of_id}
        new_ids = {c.source_name for c in new_cols if c.part_of_id}
        if change_type == ChangeType.column_renamed:
            if removed[0].part_of_id != added[0].part_of_id:
                needs_human = True
            elif (prev_ids - {removed[0].source_name}) != (new_ids - {added[0].source_name}):
                needs_human = True
        elif prev_ids != new_ids:
            needs_human = True

    return SchemaDiff(
        change_type=change_type,
        needs_human=needs_human,
        summary={
            "added": [c.source_name for c in added],
            "removed": [c.source_name for c in removed],
        },
    )

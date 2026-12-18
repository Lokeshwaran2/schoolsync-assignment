from __future__ import annotations

import json

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.domain.types import SWAPPED_DATE_FORMATS
from app.domain.validation import MAX_SAMPLE_ROWS, TYPE_CAST_MAX_FAILURE_RATE, _make_check
from app.schemas.requests import ColumnSchema, ColumnType
from app.schemas.responses import CheckResult, SampleRow
from app.workers.build_worker import SAFE_CAST_DATE_SQL, SAFE_CAST_JSONB_SQL


def validate_suggestion_in_db(
    db: Session,
    tenant_id: str,
    dataset: str,
    columns: list[ColumnSchema],
    total_rows: int,
) -> list[CheckResult]:
    """Run suggestion checks directly inside PostgreSQL for large datasets."""
    db.execute(text(SAFE_CAST_DATE_SQL))
    db.execute(text(SAFE_CAST_JSONB_SQL))

    checks: list[CheckResult] = []

    for col in columns:
        name = col.source_name
        empty_arr = list(col.empty_values)

        # 1. column_exists
        exists_row = db.execute(
            text(
                "SELECT EXISTS("
                "  SELECT 1 FROM raw_records "
                "  WHERE tenant_id = :t AND dataset = :d AND row_data ? :col"
                ")"
            ),
            {"t": tenant_id, "d": dataset, "col": name},
        ).one()
        exists = bool(exists_row[0])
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

        # Evaluate column values once in SQL if any value check is needed
        need_type = col.type != ColumnType.text
        need_lz = col.type in (ColumnType.integer, ColumnType.decimal)
        need_ambig = col.type == ColumnType.date and col.format in SWAPPED_DATE_FORMATS
        need_empty = not col.can_be_empty

        if need_type or need_lz or need_ambig or need_empty:
            swapped_fmt = SWAPPED_DATE_FORMATS.get(col.format or "", "")
            agg = db.execute(
                text(
                    """
                    WITH vals AS (
                        SELECT
                            r.source_file,
                            r.source_row,
                            v.trimmed,
                            v.is_empty,
                            CASE
                                WHEN NOT v.is_empty AND :need_type THEN
                                    pg_temp.cast_jsonb(v.trimmed, :col_type, :fmt) IS NOT NULL
                                ELSE true
                            END AS cast_ok,
                            CASE
                                WHEN NOT v.is_empty AND :need_lz THEN
                                    v.trimmed ~ '^[+-]?0[0-9]'
                                ELSE false
                            END AS has_lz,
                            CASE
                                WHEN NOT v.is_empty AND :need_ambig THEN
                                    pg_temp.safe_cast_date(v.trimmed, :fmt) IS NOT NULL
                                ELSE false
                            END AS date_ok,
                            CASE
                                WHEN NOT v.is_empty AND :need_ambig THEN
                                    pg_temp.safe_cast_date(v.trimmed, :swapped_fmt) IS NOT NULL
                                ELSE false
                            END AS date_swapped_ok
                        FROM raw_records r
                        CROSS JOIN LATERAL (
                            SELECT
                                r.row_data ->> :col AS raw_val,
                                btrim(r.row_data ->> :col) AS trimmed
                        ) raw_v
                        CROSS JOIN LATERAL (
                            SELECT
                                raw_v.trimmed,
                                (
                                    raw_v.raw_val IS NULL
                                    OR raw_v.trimmed = ''
                                    OR raw_v.trimmed = ANY(CAST(:empty_arr AS text[]))
                                ) AS is_empty
                        ) v
                        WHERE r.tenant_id = :t AND r.dataset = :d
                    )
                    SELECT
                        COUNT(*) FILTER (WHERE NOT is_empty) AS non_empty_cnt,
                        COUNT(*) FILTER (WHERE NOT is_empty AND NOT cast_ok) AS cast_fail_cnt,
                        COALESCE(
                            (SELECT jsonb_agg(jsonb_build_object('source_file', source_file, 'source_row', source_row))
                             FROM (SELECT source_file, source_row FROM vals WHERE NOT is_empty AND NOT cast_ok ORDER BY source_file, source_row LIMIT 10) s1),
                            '[]'::jsonb
                        ) AS cast_samples,
                        COUNT(*) FILTER (WHERE NOT is_empty AND has_lz) AS lz_fail_cnt,
                        COALESCE(
                            (SELECT jsonb_agg(jsonb_build_object('source_file', source_file, 'source_row', source_row))
                             FROM (SELECT source_file, source_row FROM vals WHERE NOT is_empty AND has_lz ORDER BY source_file, source_row LIMIT 10) s2),
                            '[]'::jsonb
                        ) AS lz_samples,
                        COUNT(*) FILTER (WHERE date_ok) AS ambig_checked_cnt,
                        COUNT(*) FILTER (WHERE date_ok AND date_swapped_ok) AS ambig_fail_cnt,
                        COALESCE(
                            (SELECT jsonb_agg(jsonb_build_object('source_file', source_file, 'source_row', source_row))
                             FROM (SELECT source_file, source_row FROM vals WHERE date_ok AND date_swapped_ok ORDER BY source_file, source_row LIMIT 10) s3),
                            '[]'::jsonb
                        ) AS ambig_samples,
                        COUNT(*) FILTER (WHERE is_empty) AS empty_cnt,
                        COALESCE(
                            (SELECT jsonb_agg(jsonb_build_object('source_file', source_file, 'source_row', source_row))
                             FROM (SELECT source_file, source_row FROM vals WHERE is_empty ORDER BY source_file, source_row LIMIT 10) s4),
                            '[]'::jsonb
                        ) AS empty_samples
                    FROM vals
                    """
                ),
                {
                    "t": tenant_id,
                    "d": dataset,
                    "col": name,
                    "col_type": col.type.value,
                    "fmt": col.format or "",
                    "swapped_fmt": swapped_fmt,
                    "empty_arr": empty_arr,
                    "need_type": need_type,
                    "need_lz": need_lz,
                    "need_ambig": need_ambig,
                },
            ).one()

            non_empty_cnt = int(agg[0])
            if need_type:
                cast_fail = int(agg[1])
                rate = (cast_fail / non_empty_cnt) if non_empty_cnt > 0 else 0.0
                checks.append(
                    _make_check(
                        check="type_cast",
                        column=name,
                        passed=rate <= TYPE_CAST_MAX_FAILURE_RATE,
                        checked=non_empty_cnt,
                        failed=cast_fail,
                        sample_rows=[SampleRow.model_validate(s) for s in agg[2]],
                    )
                )
            if need_lz:
                lz_fail = int(agg[3])
                checks.append(
                    _make_check(
                        check="leading_zeros",
                        column=name,
                        passed=lz_fail == 0,
                        checked=non_empty_cnt,
                        failed=lz_fail,
                        sample_rows=[SampleRow.model_validate(s) for s in agg[4]],
                    )
                )
            if need_ambig:
                amb_checked = int(agg[5])
                amb_fail = int(agg[6])
                checks.append(
                    _make_check(
                        check="date_ambiguous",
                        column=name,
                        passed=not (amb_checked > 0 and amb_fail == amb_checked),
                        checked=amb_checked,
                        failed=amb_fail,
                        sample_rows=[SampleRow.model_validate(s) for s in agg[7]],
                    )
                )
            if need_empty:
                emp_fail = int(agg[8])
                checks.append(
                    _make_check(
                        check="not_empty",
                        column=name,
                        passed=emp_fail == 0,
                        checked=total_rows,
                        failed=emp_fail,
                        sample_rows=[SampleRow.model_validate(s) for s in agg[9]],
                    )
                )

    # Table-level checks
    id_cols = [c for c in columns if c.part_of_id]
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
        id_specs = json.dumps(
            [{"source_name": c.source_name, "empty_values": list(c.empty_values)} for c in id_cols]
        )
        id_names = [c.source_name for c in id_cols]
        id_key_expr = (
            "ARRAY[" + ", ".join(f"btrim(r.row_data ->> :id_{i})" for i in range(len(id_names))) + "]"
        )
        id_params = {f"id_{i}": nm for i, nm in enumerate(id_names)}
        id_agg = db.execute(
            text(
                f"""
                WITH id_specs AS (
                    SELECT
                        (x->>'source_name')::text AS source_name,
                        ARRAY(SELECT jsonb_array_elements_text(x->'empty_values')) AS empty_values
                    FROM jsonb_array_elements(CAST(:id_specs AS jsonb)) AS x
                ),
                id_rows AS (
                    SELECT
                        r.source_file,
                        r.source_row,
                        EXISTS(
                            SELECT 1 FROM id_specs s
                            WHERE r.row_data ->> s.source_name IS NULL
                               OR btrim(r.row_data ->> s.source_name) = ''
                               OR btrim(r.row_data ->> s.source_name) = ANY(s.empty_values)
                        ) AS any_empty,
                        {id_key_expr} AS id_key
                    FROM raw_records r
                    WHERE r.tenant_id = :t AND r.dataset = :d
                ),
                full_ids AS (
                    SELECT
                        source_file,
                        source_row,
                        ROW_NUMBER() OVER (PARTITION BY id_key ORDER BY source_file ASC, source_row ASC) AS rn
                    FROM id_rows
                    WHERE NOT any_empty
                )
                SELECT
                    COUNT(*) FILTER (WHERE any_empty) AS empty_cnt,
                    COALESCE(
                        (SELECT jsonb_agg(jsonb_build_object('source_file', source_file, 'source_row', source_row))
                         FROM (SELECT source_file, source_row FROM id_rows WHERE any_empty ORDER BY source_file, source_row LIMIT {MAX_SAMPLE_ROWS}) e1),
                        '[]'::jsonb
                    ) AS empty_samples,
                    (SELECT COUNT(*) FROM full_ids) AS full_cnt,
                    (SELECT COUNT(*) FROM full_ids WHERE rn > 1) AS dup_cnt,
                    COALESCE(
                        (SELECT jsonb_agg(jsonb_build_object('source_file', source_file, 'source_row', source_row))
                         FROM (SELECT source_file, source_row FROM full_ids WHERE rn > 1 ORDER BY source_file, source_row LIMIT {MAX_SAMPLE_ROWS}) d1),
                        '[]'::jsonb
                    ) AS dup_samples
                FROM id_rows
                """
            ),
            {"t": tenant_id, "d": dataset, "id_specs": id_specs, **id_params},
        ).one()

        empty_cnt = int(id_agg[0])
        full_cnt = int(id_agg[2])
        dup_cnt = int(id_agg[3])
        checks.append(
            _make_check(
                check="id_not_empty",
                column=None,
                passed=empty_cnt == 0,
                checked=total_rows,
                failed=empty_cnt,
                sample_rows=[SampleRow.model_validate(s) for s in id_agg[1]],
            )
        )
        checks.append(
            _make_check(
                check="id_unique",
                column=None,
                passed=dup_cnt == 0,
                checked=full_cnt,
                failed=dup_cnt,
                sample_rows=[SampleRow.model_validate(s) for s in id_agg[4]],
            )
        )

    return checks

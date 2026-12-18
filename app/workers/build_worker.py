from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from typing import Any

import psycopg

from app.core.config import get_settings
from app.core.logging import get_logger
from app.schemas.requests import ColumnSchema

logger = get_logger(__name__)

_executor: ThreadPoolExecutor | None = None

SAFE_CAST_DATE_SQL = """
CREATE OR REPLACE FUNCTION pg_temp.safe_cast_date(val text, fmt text)
RETURNS text LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE
    d date;
BEGIN
    IF fmt = 'DD/MM/YYYY' AND val ~ '^\\d{2}/\\d{2}/\\d{4}$' THEN
        d := to_date(val, 'DD/MM/YYYY');
        IF to_char(d, 'DD/MM/YYYY') = val THEN RETURN to_char(d, 'YYYY-MM-DD'); END IF;
    ELSIF fmt = 'MM/DD/YYYY' AND val ~ '^\\d{2}/\\d{2}/\\d{4}$' THEN
        d := to_date(val, 'MM/DD/YYYY');
        IF to_char(d, 'MM/DD/YYYY') = val THEN RETURN to_char(d, 'YYYY-MM-DD'); END IF;
    ELSIF fmt = 'DD-MM-YYYY' AND val ~ '^\\d{2}-\\d{2}-\\d{4}$' THEN
        d := to_date(val, 'DD-MM-YYYY');
        IF to_char(d, 'DD-MM-YYYY') = val THEN RETURN to_char(d, 'YYYY-MM-DD'); END IF;
    ELSIF fmt = 'MM-DD-YYYY' AND val ~ '^\\d{2}-\\d{2}-\\d{4}$' THEN
        d := to_date(val, 'MM-DD-YYYY');
        IF to_char(d, 'MM-DD-YYYY') = val THEN RETURN to_char(d, 'YYYY-MM-DD'); END IF;
    ELSIF fmt = 'YYYY-MM-DD' AND val ~ '^\\d{4}-\\d{2}-\\d{2}$' THEN
        d := to_date(val, 'YYYY-MM-DD');
        IF to_char(d, 'YYYY-MM-DD') = val THEN RETURN to_char(d, 'YYYY-MM-DD'); END IF;
    ELSIF fmt = 'DD-Mon-YYYY' AND val ~ '^\\d{2}-[A-Za-z]{3}-\\d{4}$' THEN
        d := to_date(val, 'DD-Mon-YYYY');
        IF lower(to_char(d, 'DD-Mon-YYYY')) = lower(val) THEN RETURN to_char(d, 'YYYY-MM-DD'); END IF;
    END IF;
    RETURN NULL;
EXCEPTION WHEN OTHERS THEN
    RETURN NULL;
END;
$$;
"""

SAFE_CAST_JSONB_SQL = """
CREATE OR REPLACE FUNCTION pg_temp.cast_jsonb(val text, col_type text, fmt text)
RETURNS jsonb LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE
    d_str text;
BEGIN
    IF col_type = 'text' THEN
        RETURN to_jsonb(val);
    ELSIF col_type = 'integer' THEN
        IF val ~ '^[+-]?[0-9]+$' THEN
            RETURN to_jsonb(val::numeric);
        END IF;
        RETURN NULL;
    ELSIF col_type = 'decimal' THEN
        IF val ~ '^[+-]?(?:[0-9]+(?:\\.[0-9]*)?|\\.[0-9]+)$' THEN
            RETURN to_jsonb(val::numeric);
        END IF;
        RETURN NULL;
    ELSIF col_type = 'boolean' THEN
        IF lower(val) IN ('y', 'yes', 'true', 't', '1') THEN
            RETURN to_jsonb(true);
        ELSIF lower(val) IN ('n', 'no', 'false', 'f', '0') THEN
            RETURN to_jsonb(false);
        END IF;
        RETURN NULL;
    ELSIF col_type = 'date' THEN
        d_str := pg_temp.safe_cast_date(val, fmt);
        IF d_str IS NOT NULL THEN
            RETURN to_jsonb(d_str);
        END IF;
        RETURN NULL;
    END IF;
    RETURN NULL;
EXCEPTION WHEN OTHERS THEN
    RETURN NULL;
END;
$$;
"""


def get_build_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        settings = get_settings()
        _executor = ThreadPoolExecutor(
            max_workers=settings.build_workers,
            thread_name_prefix="schoolsync-build",
        )
    return _executor


def shutdown_build_executor() -> None:
    global _executor
    if _executor is not None:
        _executor.shutdown(wait=False)
        _executor = None


def submit_build_job(job_id: str) -> None:
    """Enqueue a build job on the in-process worker pool."""
    get_build_executor().submit(run_build_job, job_id)


def run_build_job(job_id: str) -> None:
    """Execute a clean-table build job set-based inside PostgreSQL."""
    settings = get_settings()
    try:
        with psycopg.connect(settings.database_url) as conn:
            with conn.transaction():
                row = conn.execute(
                    "SELECT tenant_id, dataset, version FROM build_jobs WHERE id = %s FOR UPDATE",
                    (job_id,),
                ).fetchone()
                if row is None:
                    return
                tenant_id, dataset, version = row
                ver_row = conn.execute(
                    "SELECT columns FROM schema_versions "
                    "WHERE tenant_id = %s AND dataset = %s AND version = %s",
                    (tenant_id, dataset, version),
                ).fetchone()
                if ver_row is None:
                    raise RuntimeError(f"Schema version {version} not found for {tenant_id}/{dataset}")
                columns = [ColumnSchema.model_validate(c) for c in ver_row[0]]
                conn.execute(
                    "UPDATE build_jobs SET status = 'running', started_at = now() WHERE id = %s",
                    (job_id,),
                )

            col_specs = [
                {
                    "source_name": c.source_name,
                    "meaning": c.meaning.value,
                    "type": c.type.value,
                    "format": c.format or "",
                    "can_be_empty": c.can_be_empty,
                    "part_of_id": c.part_of_id,
                    "empty_values": list(c.empty_values),
                }
                for c in columns
            ]
            col_specs_json = json.dumps(col_specs, ensure_ascii=False)
            id_cols = [c.source_name for c in columns if c.part_of_id]

            with conn.transaction():
                conn.execute(SAFE_CAST_DATE_SQL)
                conn.execute(SAFE_CAST_JSONB_SQL)

                # 1. Stage per-column evaluation for all raw_records of (tenant_id, dataset)
                conn.execute(
                    """
                    CREATE TEMP TABLE pg_temp.col_defs ON COMMIT DROP AS
                    SELECT
                        (x->>'source_name')::text AS source_name,
                        (x->>'meaning')::text AS meaning,
                        (x->>'type')::text AS col_type,
                        NULLIF(x->>'format', '')::text AS fmt,
                        (x->>'can_be_empty')::boolean AS can_be_empty,
                        (x->>'part_of_id')::boolean AS part_of_id,
                        ARRAY(SELECT jsonb_array_elements_text(x->'empty_values')) AS empty_values
                    FROM jsonb_array_elements(%s::jsonb) AS x
                    """,
                    (col_specs_json,),
                )

                # 2. Record all value-level rejections (empty_not_allowed, cannot_convert)
                conn.execute(
                    """
                    INSERT INTO rejected_records (
                        build_id, tenant_id, dataset, version,
                        source_file, source_row, column_name, raw_value, reason
                    )
                    SELECT
                        %s, %s, %s, %s,
                        r.source_file, r.source_row, c.source_name, v.raw_val,
                        CASE
                            WHEN v.is_empty THEN 'empty_not_allowed'
                            ELSE 'cannot_convert'
                        END AS reason
                    FROM raw_records r
                    CROSS JOIN pg_temp.col_defs c
                    CROSS JOIN LATERAL (
                        SELECT
                            r.row_data ->> c.source_name AS raw_val,
                            btrim(r.row_data ->> c.source_name) AS trimmed
                    ) raw_v
                    CROSS JOIN LATERAL (
                        SELECT
                            raw_v.raw_val,
                            raw_v.trimmed,
                            (
                                raw_v.raw_val IS NULL
                                OR raw_v.trimmed = ''
                                OR raw_v.trimmed = ANY(c.empty_values)
                            ) AS is_empty
                    ) v
                    WHERE r.tenant_id = %s AND r.dataset = %s
                      AND (
                          (v.is_empty AND (NOT c.can_be_empty OR c.part_of_id))
                          OR (NOT v.is_empty AND pg_temp.cast_jsonb(v.trimmed, c.col_type, c.fmt) IS NULL)
                      )
                    """,
                    (job_id, tenant_id, dataset, version, tenant_id, dataset),
                )

                # 3. Build candidate clean rows for rows without any value-level rejection
                if id_cols:
                    id_expr = (
                        "ARRAY["
                        + ", ".join("btrim(r.row_data ->> %s)" for _ in id_cols)
                        + "]"
                    )
                    id_params: list[Any] = list(id_cols)
                else:
                    id_expr = "NULL::text[]"
                    id_params = []

                conn.execute(
                    f"""
                    CREATE TEMP TABLE pg_temp.valid_rows ON COMMIT DROP AS
                    SELECT
                        r.source_file,
                        r.source_row,
                        {id_expr} AS id_key,
                        (
                            SELECT jsonb_object_agg(
                                c.meaning,
                                CASE
                                    WHEN v.is_empty THEN 'null'::jsonb
                                    ELSE pg_temp.cast_jsonb(v.trimmed, c.col_type, c.fmt)
                                END
                            )
                            FROM pg_temp.col_defs c
                            CROSS JOIN LATERAL (
                                SELECT
                                    r.row_data ->> c.source_name AS raw_val,
                                    btrim(r.row_data ->> c.source_name) AS trimmed
                            ) raw_v
                            CROSS JOIN LATERAL (
                                SELECT
                                    raw_v.trimmed,
                                    (
                                        raw_v.raw_val IS NULL
                                        OR raw_v.trimmed = ''
                                        OR raw_v.trimmed = ANY(c.empty_values)
                                    ) AS is_empty
                            ) v
                        ) AS data
                    FROM raw_records r
                    WHERE r.tenant_id = %s AND r.dataset = %s
                      AND NOT EXISTS (
                          SELECT 1 FROM rejected_records rr
                          WHERE rr.build_id = %s
                            AND rr.source_file = r.source_file
                            AND rr.source_row = r.source_row
                      )
                    """,
                    (*id_params, tenant_id, dataset, job_id),
                )

                if id_cols:
                    conn.execute(
                        """
                        INSERT INTO clean_records (
                            build_id, tenant_id, dataset, version, source_file, source_row, data
                        )
                        SELECT %s, %s, %s, %s, source_file, source_row, data
                        FROM (
                            SELECT
                                source_file, source_row, data,
                                ROW_NUMBER() OVER (
                                    PARTITION BY id_key
                                    ORDER BY source_file ASC, source_row ASC
                                ) AS rn
                            FROM pg_temp.valid_rows
                        ) t
                        WHERE rn = 1
                        """,
                        (job_id, tenant_id, dataset, version),
                    )
                    conn.execute(
                        """
                        INSERT INTO rejected_records (
                            build_id, tenant_id, dataset, version,
                            source_file, source_row, column_name, raw_value, reason
                        )
                        SELECT
                            %s, %s, %s, %s,
                            source_file, source_row, NULL, array_to_string(id_key, ' | '), 'duplicate_id'
                        FROM (
                            SELECT
                                source_file, source_row, id_key,
                                ROW_NUMBER() OVER (
                                    PARTITION BY id_key
                                    ORDER BY source_file ASC, source_row ASC
                                ) AS rn
                            FROM pg_temp.valid_rows
                        ) t
                        WHERE rn > 1
                        """,
                        (job_id, tenant_id, dataset, version),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO clean_records (
                            build_id, tenant_id, dataset, version, source_file, source_row, data
                        )
                        SELECT %s, %s, %s, %s, source_file, source_row, data
                        FROM pg_temp.valid_rows
                        """,
                        (job_id, tenant_id, dataset, version),
                    )

                counts = conn.execute(
                    """
                    SELECT
                        (SELECT COUNT(*) FROM clean_records WHERE build_id = %s) AS loaded,
                        (SELECT COUNT(DISTINCT (source_file, source_row))
                         FROM rejected_records WHERE build_id = %s) AS rejected
                    """,
                    (job_id, job_id),
                ).fetchone()
                assert counts is not None
                rows_loaded = int(counts[0])
                rows_rejected = int(counts[1])
                rows_received = rows_loaded + rows_rejected

                conn.execute(
                    "UPDATE schema_versions SET active_build_id = %s "
                    "WHERE tenant_id = %s AND dataset = %s AND version = %s",
                    (job_id, tenant_id, dataset, version),
                )
                conn.execute(
                    "UPDATE build_jobs SET status = 'succeeded', "
                    "rows_received = %s, rows_loaded = %s, rows_rejected = %s, "
                    "finished_at = now() WHERE id = %s",
                    (rows_received, rows_loaded, rows_rejected, job_id),
                )
                conn.execute(
                    "DELETE FROM clean_records "
                    "WHERE tenant_id = %s AND dataset = %s AND version = %s AND build_id != %s",
                    (tenant_id, dataset, version, job_id),
                )
                conn.execute(
                    "DELETE FROM rejected_records "
                    "WHERE tenant_id = %s AND dataset = %s AND version = %s AND build_id != %s",
                    (tenant_id, dataset, version, job_id),
                )

            logger.info(
                "Build job succeeded",
                extra={
                    "tenant_id": tenant_id,
                    "operation": "build_clean_table",
                },
            )
    except Exception as exc:
        logger.exception("Build job failed", extra={"error": type(exc).__name__})
        try:
            with psycopg.connect(settings.database_url) as err_conn:
                with err_conn.transaction():
                    err_conn.execute(
                        "UPDATE build_jobs SET status = 'failed', error = %s, finished_at = now() "
                        "WHERE id = %s",
                        (str(exc)[:500], job_id),
                    )
        except Exception:
            logger.exception("Failed to mark build job as failed")

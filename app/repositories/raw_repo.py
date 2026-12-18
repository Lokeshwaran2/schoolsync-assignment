from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


def dataset_exists(db: Session, tenant_id: str, dataset: str) -> bool:
    """Return True if raw_records has at least one row for (tenant_id, dataset)."""
    row = db.execute(
        text(
            "SELECT 1 FROM raw_records "
            "WHERE tenant_id = :tenant_id AND dataset = :dataset LIMIT 1"
        ),
        {"tenant_id": tenant_id, "dataset": dataset},
    ).first()
    return row is not None


def count_raw_rows(db: Session, tenant_id: str, dataset: str) -> int:
    """Return total raw row count for (tenant_id, dataset)."""
    row = db.execute(
        text(
            "SELECT COUNT(*) FROM raw_records "
            "WHERE tenant_id = :tenant_id AND dataset = :dataset"
        ),
        {"tenant_id": tenant_id, "dataset": dataset},
    ).one()
    return int(row[0])


def fetch_raw_rows(
    db: Session,
    tenant_id: str,
    dataset: str,
) -> list[tuple[str, int, dict[str, Any]]]:
    """Fetch all raw rows for (tenant_id, dataset) ordered by (source_file, source_row)."""
    result = db.execute(
        text(
            "SELECT source_file, source_row, row_data "
            "FROM raw_records "
            "WHERE tenant_id = :tenant_id AND dataset = :dataset "
            "ORDER BY source_file ASC, source_row ASC"
        ),
        {"tenant_id": tenant_id, "dataset": dataset},
    )
    return [(r[0], r[1], r[2]) for r in result]

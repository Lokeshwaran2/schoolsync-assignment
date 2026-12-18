from __future__ import annotations

from typing import Literal

from app.schemas.responses import JoinCheckResponse


def compute_join_metrics(
    left_rows: int,
    right_rows: int,
    left_non_empty_rows: int,
    left_matched_rows: int,
    left_unique: bool,
    right_unique: bool,
    double_counts: bool,
) -> JoinCheckResponse:
    """Compute join cardinality, match rate, and safety decision."""
    if left_unique and right_unique:
        kind: Literal["one_to_one", "many_to_one", "one_to_many", "many_to_many"] = "one_to_one"
    elif not left_unique and right_unique:
        kind = "many_to_one"
    elif left_unique and not right_unique:
        kind = "one_to_many"
    else:
        kind = "many_to_many"

    match_rate = (left_matched_rows / left_non_empty_rows) if left_non_empty_rows > 0 else 0.0
    decision: Literal["safe", "unsafe"] = "safe" if (not double_counts and match_rate >= 0.95) else "unsafe"

    return JoinCheckResponse(
        left_rows=left_rows,
        right_rows=right_rows,
        left_unique=left_unique,
        right_unique=right_unique,
        match_rate=match_rate,
        kind=kind,
        double_counts=double_counts,
        decision=decision,
    )

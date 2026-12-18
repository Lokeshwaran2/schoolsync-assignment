from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from app.schemas.requests import ChangeType, ColumnSchema


class SampleRow(BaseModel):
    source_file: str
    source_row: int


class CheckResult(BaseModel):
    check: Literal[
        "column_exists",
        "type_cast",
        "leading_zeros",
        "date_ambiguous",
        "not_empty",
        "id_present",
        "id_not_empty",
        "id_unique",
    ]
    column: str | None
    passed: bool
    checked: int
    failed: int
    failure_rate: float
    sample_rows: list[SampleRow]


class SuggestionResult(BaseModel):
    suggestion_id: str
    dataset: str
    decision: Literal["approved", "needs_review", "rejected"]
    version: int | None
    change_type: ChangeType | None
    checks: list[CheckResult]


class VersionSummary(BaseModel):
    version: int
    change_type: ChangeType
    created_at: datetime


class VersionListResponse(BaseModel):
    dataset: str
    versions: list[VersionSummary]


class VersionDetail(BaseModel):
    dataset: str
    version: int
    change_type: ChangeType
    columns: list[ColumnSchema]
    created_at: datetime


class BuildAcceptedResponse(BaseModel):
    job_id: str


class JobResponse(BaseModel):
    job_id: str
    dataset: str
    version: int
    status: Literal["queued", "running", "succeeded", "failed"]
    rows_received: int | None
    rows_loaded: int | None
    rows_rejected: int | None
    error: str | None = None


class RowsPageResponse(BaseModel):
    dataset: str
    version: int
    rows: list[dict[str, Any]]
    next_cursor: str | None


class RejectedItem(BaseModel):
    source_file: str
    source_row: int
    column: str | None
    value: str | None
    reason: Literal["cannot_convert", "empty_not_allowed", "duplicate_id"]


class RejectedPageResponse(BaseModel):
    dataset: str
    version: int
    items: list[RejectedItem]
    next_cursor: str | None


class JoinCheckResponse(BaseModel):
    left_rows: int
    right_rows: int
    left_unique: bool
    right_unique: bool
    match_rate: float
    kind: Literal["one_to_one", "many_to_one", "one_to_many", "many_to_many"]
    double_counts: bool
    decision: Literal["safe", "unsafe"]


class ActivateResponse(BaseModel):
    dataset: str
    active_version: int

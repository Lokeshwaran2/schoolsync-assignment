from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, model_validator

ALLOWED_DATE_FORMATS = (
    "DD/MM/YYYY",
    "MM/DD/YYYY",
    "DD-MM-YYYY",
    "MM-DD-YYYY",
    "YYYY-MM-DD",
    "DD-Mon-YYYY",
)


class Meaning(str, Enum):
    student_id = "student_id"
    student_name = "student_name"
    class_ = "class"
    section = "section"
    date_of_birth = "date_of_birth"
    admission_date = "admission_date"
    house = "house"
    class_teacher = "class_teacher"
    room = "room"
    class_strength = "class_strength"
    date = "date"
    attendance_status = "attendance_status"
    subject = "subject"
    exam = "exam"
    exam_date = "exam_date"
    marks = "marks"
    max_marks = "max_marks"
    remarks = "remarks"
    other = "other"


class ColumnType(str, Enum):
    text = "text"
    integer = "integer"
    decimal = "decimal"
    date = "date"
    boolean = "boolean"


class ChangeType(str, Enum):
    first_version = "first_version"
    column_added = "column_added"
    column_removed = "column_removed"
    column_renamed = "column_renamed"
    type_widened = "type_widened"
    other = "other"


class ColumnSchema(BaseModel):
    source_name: str = Field(..., min_length=1, max_length=200)
    meaning: Meaning
    type: ColumnType
    format: str | None = None
    can_be_empty: bool
    part_of_id: bool
    empty_values: list[str] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_date_format(self) -> ColumnSchema:
        if self.type == ColumnType.date:
            if not self.format or self.format not in ALLOWED_DATE_FORMATS:
                raise ValueError(
                    f"Date column '{self.source_name}' must specify a valid format: {', '.join(ALLOWED_DATE_FORMATS)}"
                )
        return self


class SuggestionRequest(BaseModel):
    tenant_id: str | None = None
    dataset: str = Field(..., pattern=r"^[a-z][a-z0-9_]{0,62}$")
    columns: list[ColumnSchema] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_unique_columns(self) -> SuggestionRequest:
        seen_names: set[str] = set()
        seen_meanings: set[Meaning] = set()
        for col in self.columns:
            if col.source_name in seen_names:
                raise ValueError(f"Duplicate source_name: '{col.source_name}'")
            seen_names.add(col.source_name)
            if col.meaning in seen_meanings:
                raise ValueError(f"Duplicate meaning: '{col.meaning.value}'")
            seen_meanings.add(col.meaning)
        return self


class ColumnOverride(BaseModel):
    source_name: str = Field(..., min_length=1, max_length=200)
    meaning: Meaning | None = None
    type: ColumnType | None = None
    format: str | None = None
    can_be_empty: bool | None = None
    part_of_id: bool | None = None
    empty_values: list[str] | None = None


class ApprovalRequest(BaseModel):
    approved_by: str | None = None
    columns: list[ColumnOverride] = Field(default_factory=list)


class BuildRequest(BaseModel):
    version: int = Field(..., ge=1)


class JoinSide(BaseModel):
    dataset: str = Field(..., pattern=r"^[a-z][a-z0-9_]{0,62}$")
    column: Meaning
    version: int | None = Field(default=None, ge=1)


class JoinCheckRequest(BaseModel):
    left: JoinSide
    right: JoinSide

from enum import Enum
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel


class EvidenceType(str, Enum):
    WRONG_TOOL = "wrong_tool"
    MISSING_EVENT = "missing_event"
    UNEXPECTED_EVENT = "unexpected_event"
    WRONG_ORDER = "wrong_order"
    INVALID_ARGUMENTS = "invalid_arguments"
    CONSTRAINT_VIOLATION = "constraint_violation"
    EXTRA_RETRIES = "extra_retries"
    RUBRIC_MISMATCH = "rubric_mismatch"
    SCHEMA_VIOLATION = "schema_violation"
    LOW_CONFIDENCE = "low_confidence"


class StructuredEvidence(BaseModel):
    """Structured evidence for an evaluation mismatch per DATABASE_DESIGN.md §4."""
    id: Optional[UUID] = None
    evaluation_result_id: Optional[UUID] = None
    evidence_type: EvidenceType
    span_id: Optional[str] = None
    field_path: Optional[str] = None
    expected_value: Optional[Any] = None
    actual_value: Optional[Any] = None
    message: str

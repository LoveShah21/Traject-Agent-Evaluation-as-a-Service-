from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field

from .evidence import StructuredEvidence


class EvaluatorType(str, Enum):
    DETERMINISTIC = "DETERMINISTIC"
    LLM_JUDGE = "LLM_JUDGE"
    COMPOSITE = "COMPOSITE"


class ResultStatus(str, Enum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    ERROR = "ERROR"
    SKIPPED = "SKIPPED"


class EvaluationResultSchema(BaseModel):
    evaluator_id: Optional[UUID] = None
    evaluator_version_id: Optional[UUID] = None
    score: Optional[float] = Field(None, ge=0.0, le=1.0)
    status: ResultStatus
    duration_ms: Optional[int] = None
    evidence: List[StructuredEvidence] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)

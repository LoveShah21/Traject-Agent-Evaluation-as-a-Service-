from datetime import datetime
from enum import Enum
from typing import Any, Dict, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class EventType(str, Enum):
    LLM_CALL = "LLM_CALL"
    TOOL_CALL = "TOOL_CALL"
    RETRIEVAL = "RETRIEVAL"
    AGENT_DECISION = "AGENT_DECISION"
    ERROR = "ERROR"
    METADATA = "METADATA"


class SpanKind(str, Enum):
    INTERNAL = "INTERNAL"
    CLIENT = "CLIENT"
    SERVER = "SERVER"
    PRODUCER = "PRODUCER"
    CONSUMER = "CONSUMER"


class CanonicalEvent(BaseModel):
    """Canonical event representation of a span within an agent trajectory per System Design §5."""
    event_id: str
    trace_id: str
    span_id: str
    parent_span_id: Optional[str] = None
    timestamp: datetime
    start_time_ns: int = 0
    end_time_ns: int = 0
    event_type: EventType
    actor: Optional[str] = None
    name: str
    input_ref: Optional[str] = None
    output_ref: Optional[str] = None
    tool_name: Optional[str] = None
    arguments: Optional[Dict[str, Any]] = None
    result: Optional[Any] = None
    error: Optional[str] = None
    latency_ms: Optional[int] = None
    tokens_in: Optional[int] = None
    tokens_out: Optional[int] = None
    cost: Optional[float] = None
    model: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class SpanRecord(BaseModel):
    """ClickHouse spans table record per DATABASE_DESIGN.md §7."""
    timestamp: datetime
    trace_id: str
    span_id: str
    parent_span_id: Optional[str] = ""
    project_id: UUID
    agent_version_id: UUID
    span_name: str
    span_kind: str = "INTERNAL"
    event_type: str = "METADATA"
    start_time: datetime
    end_time: datetime
    start_time_ns: int = 0
    end_time_ns: int = 0
    duration_ms: int
    model_provider: Optional[str] = ""
    model_name: Optional[str] = ""
    tool_name: Optional[str] = ""
    tool_arguments: Optional[str] = "{}"
    tool_result: Optional[str] = ""
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost: float = 0.0
    status: str = "OK"
    error_type: Optional[str] = ""
    error_message: Optional[str] = ""
    attributes: str = "{}"
    events: str = "[]"
    resource_attributes: str = "{}"

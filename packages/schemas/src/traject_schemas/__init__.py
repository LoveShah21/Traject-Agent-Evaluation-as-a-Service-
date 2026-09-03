"""Traject Shared Schemas package."""
from .evaluators import EvaluationResultSchema, EvaluatorType, ResultStatus
from .events import CanonicalEvent, EventType, SpanKind, SpanRecord
from .evidence import EvidenceType, StructuredEvidence
from .otlp import OTLPTracePayload, extract_attribute_value, parse_otlp_attributes
from .serialization import json_default, json_dumps, json_loads

__all__ = [
    "json_default",
    "json_dumps",
    "json_loads",
    "CanonicalEvent",
    "EventType",
    "SpanKind",
    "SpanRecord",
    "EvidenceType",
    "StructuredEvidence",
    "EvaluatorType",
    "ResultStatus",
    "EvaluationResultSchema",
    "OTLPTracePayload",
    "parse_otlp_attributes",
    "extract_attribute_value",
]

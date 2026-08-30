"""Traject Shared Schemas package."""
from .events import CanonicalEvent, EventType, SpanKind, SpanRecord
from .evidence import EvidenceType, StructuredEvidence
from .evaluators import EvaluatorType, ResultStatus, EvaluationResultSchema
from .otlp import OTLPTracePayload, parse_otlp_attributes, extract_attribute_value

__all__ = [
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

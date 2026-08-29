import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from uuid import UUID
from traject_schemas.events import CanonicalEvent, EventType, SpanRecord


def parse_timestamp(ts: Any) -> datetime:
    if isinstance(ts, datetime):
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    if isinstance(ts, (int, float)):
        # If in nanoseconds
        if ts > 1e16:
            return datetime.fromtimestamp(ts / 1e9, tz=timezone.utc)
        if ts > 1e11:
            return datetime.fromtimestamp(ts / 1e3, tz=timezone.utc)
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    if isinstance(ts, str):
        try:
            return datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except Exception:
            return datetime.now(timezone.utc)
    return datetime.now(timezone.utc)


def normalize_span_to_event(
    span_data: Dict[str, Any],
    project_id: Optional[UUID] = None,
    agent_version_id: Optional[UUID] = None
) -> CanonicalEvent:
    """Converts a raw or semi-structured span into a CanonicalEvent."""
    span_id = str(span_data.get("span_id", ""))
    trace_id = str(span_data.get("trace_id", ""))
    parent_span_id = span_data.get("parent_span_id")
    if parent_span_id:
        parent_span_id = str(parent_span_id)
    else:
        parent_span_id = None

    name = span_data.get("name") or span_data.get("span_name", "unknown")
    attributes = span_data.get("attributes", {})
    if isinstance(attributes, str):
        try:
            attributes = json.loads(attributes)
        except Exception:
            attributes = {}

    start_time = parse_timestamp(span_data.get("start_time") or span_data.get("timestamp"))
    end_time = parse_timestamp(span_data.get("end_time") or span_data.get("timestamp"))
    duration_ms = span_data.get("duration_ms")
    if duration_ms is None:
        duration_ms = max(0, int((end_time - start_time).total_seconds() * 1000))

    # Detect EventType
    event_type_str = span_data.get("event_type") or attributes.get("traject.event_type")
    tool_name = span_data.get("tool_name") or attributes.get("tool.name") or attributes.get("gen_ai.tool.name")

    if event_type_str:
        try:
            event_type = EventType(event_type_str)
        except ValueError:
            event_type = EventType.METADATA
    elif tool_name or "tool" in name.lower() or attributes.get("tool.arguments"):
        event_type = EventType.TOOL_CALL
    elif attributes.get("gen_ai.system") or attributes.get("llm.request.type") or "llm" in name.lower() or "openai" in name.lower() or "anthropic" in name.lower() or "chat" in name.lower():
        event_type = EventType.LLM_CALL
    elif "retriev" in name.lower() or attributes.get("retrieval.query"):
        event_type = EventType.RETRIEVAL
    elif span_data.get("status") == "ERROR" or attributes.get("error"):
        event_type = EventType.ERROR
    else:
        event_type = EventType.METADATA

    # Extract tool arguments
    tool_args = span_data.get("tool_arguments") or attributes.get("tool.arguments")
    if isinstance(tool_args, str):
        try:
            tool_args = json.loads(tool_args)
        except Exception:
            tool_args = {"raw": tool_args}

    # Extract tool result
    tool_result = span_data.get("tool_result") or attributes.get("tool.result")
    if isinstance(tool_result, str):
        try:
            tool_result = json.loads(tool_result)
        except Exception:
            pass

    # Extract token and cost metadata
    tokens_in = span_data.get("input_tokens") or attributes.get("gen_ai.usage.input_tokens") or attributes.get("llm.tokens.prompt")
    tokens_out = span_data.get("output_tokens") or attributes.get("gen_ai.usage.output_tokens") or attributes.get("llm.tokens.completion")
    model = span_data.get("model_name") or attributes.get("gen_ai.request.model") or attributes.get("llm.model")

    return CanonicalEvent(
        event_id=span_id,
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id=parent_span_id,
        timestamp=start_time,
        event_type=event_type,
        actor=attributes.get("actor", "agent"),
        name=name,
        tool_name=tool_name,
        arguments=tool_args,
        result=tool_result,
        error=span_data.get("error_message") or attributes.get("error.message"),
        latency_ms=duration_ms,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost=span_data.get("estimated_cost"),
        model=model,
        metadata=attributes
    )

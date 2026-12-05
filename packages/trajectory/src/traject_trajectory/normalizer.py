import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

from traject_schemas.events import CanonicalEvent, EventType, SpanRecord
from traject_schemas.otlp import parse_otlp_attributes


def parse_timestamp_ns(ts: Any) -> int:
    """Parses a timestamp into Unix epoch nanoseconds (int), preserving full nanosecond precision."""
    if ts is None:
        return 0
    if isinstance(ts, bool):
        return 0
    if isinstance(ts, datetime):
        dt = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        return int(round(dt.timestamp() * 1_000_000_000))
    if isinstance(ts, int):
        if ts > 10**16:
            return ts
        if ts > 10**13:
            return ts * 1_000
        if ts > 10**10:
            return ts * 1_000_000
        return ts * 1_000_000_000
    if isinstance(ts, float):
        if ts > 1e16:
            return int(ts)
        if ts > 1e13:
            return int(ts * 1_000)
        if ts > 1e10:
            return int(ts * 1_000_000)
        return int(ts * 1_000_000_000)
    if isinstance(ts, str):
        s = ts.strip()
        if not s:
            return 0
        if s.isdigit():
            return parse_timestamp_ns(int(s))
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            return int(round(dt.timestamp() * 1_000_000_000))
        except Exception:
            return 0
    return 0


def parse_timestamp(ts: Any) -> datetime:
    if isinstance(ts, datetime):
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    if isinstance(ts, (int, float)):
        # If in nanoseconds
        if ts > 1e16:
            return datetime.fromtimestamp(ts / 1e9, tz=timezone.utc)
        # If in microseconds
        if ts > 1e13:
            return datetime.fromtimestamp(ts / 1e6, tz=timezone.utc)
        # If in milliseconds
        if ts > 1e10:
            return datetime.fromtimestamp(ts / 1e3, tz=timezone.utc)
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    if isinstance(ts, str):
        try:
            # Check if numeric string in nanoseconds
            if ts.isdigit():
                num = int(ts)
                return parse_timestamp(num)
            return datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except Exception:
            return datetime.now(timezone.utc)
    return datetime.now(timezone.utc)


def parse_otlp_resource_spans(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Flattens standard OTLP JSON (resourceSpans / scopeSpans / spans) into a list of normalized span dictionaries."""
    flat_spans: List[Dict[str, Any]] = []

    # If payload already has top-level "spans"
    if "spans" in payload and isinstance(payload["spans"], list) and not payload.get("resourceSpans"):
        for span in payload["spans"]:
            flat_spans.append(span)
        return flat_spans

    resource_spans_list = payload.get("resourceSpans") or payload.get("resource_spans") or []
    for r_span in resource_spans_list:
        resource = r_span.get("resource", {})
        resource_attrs = parse_otlp_attributes(resource.get("attributes", []))

        scope_spans_list = r_span.get("scopeSpans") or r_span.get("scope_spans") or []
        for s_span in scope_spans_list:
            spans_list = s_span.get("spans", [])
            for span in spans_list:
                span_attrs = parse_otlp_attributes(span.get("attributes", []))
                
                # Combine resource and span attributes (span attrs take precedence)
                merged_attrs = {**resource_attrs, **span_attrs}
                
                trace_id = span.get("traceId") or span.get("trace_id", "")
                span_id = span.get("spanId") or span.get("span_id", "")
                parent_span_id = span.get("parentSpanId") or span.get("parent_span_id") or ""
                
                start_nano = span.get("startTimeUnixNano") or span.get("start_time_unix_nano")
                end_nano = span.get("endTimeUnixNano") or span.get("end_time_unix_nano")
                start_time = parse_timestamp(start_nano)
                end_time = parse_timestamp(end_nano) if end_nano else start_time
                start_time_ns = parse_timestamp_ns(start_nano) if start_nano is not None else parse_timestamp_ns(start_time)
                end_time_ns = parse_timestamp_ns(end_nano) if end_nano is not None else start_time_ns
                duration_ms = max(0, int((end_time - start_time).total_seconds() * 1000))

                status_obj = span.get("status", {})
                status_code = status_obj.get("code")
                # In OTel status code 2 = ERROR, 1 = OK, 0 = UNSET
                is_error = status_code == 2 or str(status_obj.get("status", "")).upper() == "ERROR" or "error" in merged_attrs

                flat_spans.append({
                    "trace_id": str(trace_id),
                    "span_id": str(span_id),
                    "parent_span_id": str(parent_span_id) if parent_span_id else "",
                    "name": span.get("name", "unknown"),
                    "span_kind": str(span.get("kind", "INTERNAL")),
                    "start_time": start_time,
                    "end_time": end_time,
                    "start_time_ns": start_time_ns,
                    "end_time_ns": end_time_ns,
                    "duration_ms": duration_ms,
                    "attributes": merged_attrs,
                    "resource_attributes": resource_attrs,
                    "events": span.get("events", []),
                    "status": "ERROR" if is_error else "OK",
                    "error_message": status_obj.get("message") or merged_attrs.get("error.message"),
                    "error_type": merged_attrs.get("error.type")
                })

    return flat_spans


def normalize_span_to_event(
    span_data: Dict[str, Any],
    project_id: Optional[UUID] = None,
    agent_version_id: Optional[UUID] = None
) -> CanonicalEvent:
    """Converts a span dictionary into a CanonicalEvent."""
    span_id = str(span_data.get("span_id", ""))
    trace_id = str(span_data.get("trace_id", ""))
    parent_span_id = span_data.get("parent_span_id")
    if parent_span_id and str(parent_span_id).strip():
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
    raw_start_ns = (
        span_data.get("start_time_ns")
        or span_data.get("startTimeUnixNano")
        or span_data.get("start_time_unix_nano")
    )
    raw_end_ns = (
        span_data.get("end_time_ns")
        or span_data.get("endTimeUnixNano")
        or span_data.get("end_time_unix_nano")
    )
    start_time_ns = parse_timestamp_ns(raw_start_ns) if raw_start_ns else parse_timestamp_ns(start_time)
    end_time_ns = parse_timestamp_ns(raw_end_ns) if raw_end_ns else parse_timestamp_ns(end_time)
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

    # Extract tool arguments (support OTel GenAI tool call attributes too)
    tool_args = (
        span_data.get("tool_arguments")
        or attributes.get("tool.arguments")
        or attributes.get("gen_ai.tool.call.arguments")
    )
    if isinstance(tool_args, str):
        try:
            tool_args = json.loads(tool_args)
        except Exception:
            tool_args = {"raw": tool_args}

    # Extract tool result or LLM completion text
    tool_result = (
        span_data.get("tool_result")
        or attributes.get("tool.result")
        or attributes.get("gen_ai.tool.call.result")
    )
    if isinstance(tool_result, str):
        try:
            tool_result = json.loads(tool_result)
        except Exception:
            pass
    if tool_result is None and event_type == EventType.LLM_CALL:
        completion_val = (
            attributes.get("gen_ai.completion")
            or attributes.get("output.text")
            or attributes.get("gen_ai.output.messages")
        )
        if completion_val is not None:
            tool_result = completion_val

    tokens_in = span_data.get("input_tokens") or attributes.get("gen_ai.usage.input_tokens") or attributes.get("llm.tokens.prompt")
    if tokens_in is not None:
        try:
            tokens_in = int(tokens_in)
        except Exception:
            tokens_in = None

    tokens_out = span_data.get("output_tokens") or attributes.get("gen_ai.usage.output_tokens") or attributes.get("llm.tokens.completion")
    if tokens_out is not None:
        try:
            tokens_out = int(tokens_out)
        except Exception:
            tokens_out = None

    cost = span_data.get("estimated_cost") or attributes.get("gen_ai.usage.cost")
    if cost is not None:
        try:
            cost = float(cost)
        except Exception:
            cost = None

    model = span_data.get("model_name") or attributes.get("gen_ai.request.model") or attributes.get("llm.model")

    return CanonicalEvent(
        event_id=span_id,
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id=parent_span_id,
        timestamp=start_time,
        start_time_ns=start_time_ns,
        end_time_ns=end_time_ns,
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
        cost=cost,
        model=model,
        metadata=attributes
    )


def span_to_clickhouse_record(
    span_data: Dict[str, Any],
    default_project_id: UUID,
    default_agent_version_id: UUID
) -> SpanRecord:
    """Converts a normalized span dictionary into a SpanRecord suitable for ClickHouse insertion."""
    attributes = span_data.get("attributes", {})
    if isinstance(attributes, str):
        try:
            attributes = json.loads(attributes)
        except Exception:
            attributes = {}

    res_attributes = span_data.get("resource_attributes", {})
    if isinstance(res_attributes, str):
        try:
            res_attributes = json.loads(res_attributes)
        except Exception:
            res_attributes = {}

    proj_id_raw = span_data.get("project_id") or attributes.get("traject.project_id") or res_attributes.get("traject.project_id")
    try:
        project_id = UUID(str(proj_id_raw)) if proj_id_raw else default_project_id
    except Exception:
        project_id = default_project_id

    agent_ver_raw = span_data.get("agent_version_id") or attributes.get("traject.agent_version_id") or res_attributes.get("traject.agent_version_id")
    try:
        agent_version_id = UUID(str(agent_ver_raw)) if agent_ver_raw else default_agent_version_id
    except Exception:
        agent_version_id = default_agent_version_id

    start_time = parse_timestamp(span_data.get("start_time") or span_data.get("timestamp"))
    end_time = parse_timestamp(span_data.get("end_time") or span_data.get("timestamp"))
    raw_start_ns = (
        span_data.get("start_time_ns")
        or span_data.get("startTimeUnixNano")
        or span_data.get("start_time_unix_nano")
    )
    raw_end_ns = (
        span_data.get("end_time_ns")
        or span_data.get("endTimeUnixNano")
        or span_data.get("end_time_unix_nano")
    )
    start_time_ns = parse_timestamp_ns(raw_start_ns) if raw_start_ns else parse_timestamp_ns(start_time)
    end_time_ns = parse_timestamp_ns(raw_end_ns) if raw_end_ns else parse_timestamp_ns(end_time)
    duration_ms = span_data.get("duration_ms")
    if duration_ms is None:
        duration_ms = max(0, int((end_time - start_time).total_seconds() * 1000))

    tool_args = span_data.get("tool_arguments") or attributes.get("tool.arguments")
    tool_args_str = json.dumps(tool_args) if isinstance(tool_args, dict) else (str(tool_args) if tool_args else "{}")

    tool_res = span_data.get("tool_result") or attributes.get("tool.result")
    tool_res_str = json.dumps(tool_res) if isinstance(tool_res, (dict, list)) else (str(tool_res) if tool_res else "")

    events_raw = span_data.get("events", [])
    events_str = json.dumps(events_raw) if isinstance(events_raw, list) else str(events_raw)

    tool_name_str = str(span_data.get("tool_name") or attributes.get("tool.name") or attributes.get("gen_ai.tool.name") or "")
    tokens_in_val = int(attributes.get("gen_ai.usage.input_tokens") or attributes.get("llm.tokens.prompt") or 0)
    tokens_out_val = int(attributes.get("gen_ai.usage.output_tokens") or attributes.get("llm.tokens.completion") or 0)
    total_tokens_val = int(attributes.get("gen_ai.usage.total_tokens") or (tokens_in_val + tokens_out_val))

    return SpanRecord(
        timestamp=start_time,
        trace_id=str(span_data.get("trace_id", "")),
        span_id=str(span_data.get("span_id", "")),
        parent_span_id=str(span_data.get("parent_span_id") or ""),
        project_id=project_id,
        agent_version_id=agent_version_id,
        span_name=str(span_data.get("name") or span_data.get("span_name", "unknown")),
        span_kind=str(span_data.get("span_kind", "INTERNAL")),
        event_type=str(span_data.get("event_type") or attributes.get("traject.event_type") or "METADATA"),
        start_time=start_time,
        end_time=end_time,
        start_time_ns=start_time_ns,
        end_time_ns=end_time_ns,
        duration_ms=int(duration_ms),
        model_provider=str(attributes.get("gen_ai.system") or attributes.get("llm.provider") or ""),
        model_name=str(attributes.get("gen_ai.request.model") or attributes.get("llm.model") or ""),
        tool_name=tool_name_str,
        tool_arguments=tool_args_str,
        tool_result=tool_res_str,
        input_tokens=tokens_in_val,
        output_tokens=tokens_out_val,
        total_tokens=total_tokens_val,
        estimated_cost=float(attributes.get("gen_ai.usage.cost") or 0.0),
        status=str(span_data.get("status", "OK")),
        error_type=str(span_data.get("error_type") or attributes.get("error.type") or ""),
        error_message=str(span_data.get("error_message") or attributes.get("error.message") or ""),
        attributes=json.dumps(attributes),
        events=events_str,
        resource_attributes=json.dumps(res_attributes)
    )

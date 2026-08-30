from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field


class OTLPAttributeValue(BaseModel):
    stringValue: Optional[str] = None
    intValue: Optional[Union[int, str]] = None
    doubleValue: Optional[float] = None
    boolValue: Optional[bool] = None
    arrayValue: Optional[Dict[str, Any]] = None
    kvlistValue: Optional[Dict[str, Any]] = None


class OTLPKeyValue(BaseModel):
    key: str
    value: Union[OTLPAttributeValue, Any]


class OTLPEvent(BaseModel):
    timeUnixNano: Optional[Union[int, str]] = None
    name: str = ""
    attributes: List[OTLPKeyValue] = Field(default_factory=list)


class OTLPStatus(BaseModel):
    message: Optional[str] = None
    code: Optional[int] = 0


class OTLPSpan(BaseModel):
    traceId: Optional[str] = None
    spanId: Optional[str] = None
    parentSpanId: Optional[str] = None
    name: str = ""
    kind: Optional[Union[int, str]] = 0
    startTimeUnixNano: Optional[Union[int, str]] = None
    endTimeUnixNano: Optional[Union[int, str]] = None
    attributes: List[OTLPKeyValue] = Field(default_factory=list)
    events: List[OTLPEvent] = Field(default_factory=list)
    status: Optional[OTLPStatus] = None


class OTLPScopeSpans(BaseModel):
    scope: Optional[Dict[str, Any]] = None
    spans: List[Dict[str, Any]] = Field(default_factory=list)


class OTLPResource(BaseModel):
    attributes: List[OTLPKeyValue] = Field(default_factory=list)


class OTLPResourceSpans(BaseModel):
    resource: Optional[Dict[str, Any]] = None
    scopeSpans: List[Dict[str, Any]] = Field(default_factory=list)


class OTLPTracePayload(BaseModel):
    """Represents a standard OTLP trace export payload (resourceSpans or direct spans)."""
    resourceSpans: Optional[List[Dict[str, Any]]] = None
    # Support alternate/flattened ingestion payloads
    spans: Optional[List[Dict[str, Any]]] = None


def extract_attribute_value(val: Any) -> Any:
    """Extracts raw value from OTLP AnyValue structure or returns plain value."""
    if isinstance(val, dict):
        if "stringValue" in val:
            return val["stringValue"]
        if "intValue" in val:
            try:
                return int(val["intValue"])
            except Exception:
                return val["intValue"]
        if "doubleValue" in val:
            return float(val["doubleValue"])
        if "boolValue" in val:
            return bool(val["boolValue"])
        if "arrayValue" in val:
            values = val["arrayValue"].get("values", [])
            return [extract_attribute_value(v) for v in values]
        if "kvlistValue" in val:
            kv_list = val["kvlistValue"].get("values", [])
            return {item.get("key"): extract_attribute_value(item.get("value")) for item in kv_list}
        return val
    return val


def parse_otlp_attributes(attrs: Any) -> Dict[str, Any]:
    """Parses a list of OTLP KeyValue dicts or a raw dict into a standard flat dictionary."""
    if not attrs:
        return {}
    if isinstance(attrs, dict):
        return {k: extract_attribute_value(v) for k, v in attrs.items()}
    if isinstance(attrs, list):
        result = {}
        for item in attrs:
            if isinstance(item, dict) and "key" in item:
                k = item["key"]
                v = item.get("value")
                result[k] = extract_attribute_value(v)
        return result
    return {}

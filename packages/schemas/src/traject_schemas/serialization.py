"""JSON serialization helpers shared by the API and worker database layers.

PostgreSQL `jsonb` columns are registered against these functions so that JSONB
round-trips as native Python objects instead of raw strings, and so that the
value types Traject routinely puts inside JSONB payloads (UUIDs, timestamps,
Decimals, Pydantic models, enums) serialize without the caller having to
pre-flatten them.
"""
import json
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import UUID


def json_default(value: Any) -> Any:
    """Fallback encoder for types `json` does not handle natively."""
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (set, frozenset)):
        return list(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    # Pydantic v2 models
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump(mode="json")
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def json_dumps(value: Any) -> str:
    """Serializes a Python object to a JSON string for a `jsonb` column."""
    return json.dumps(value, default=json_default)


def json_loads(value: Any) -> Any:
    """Deserializes a `jsonb` column value into native Python objects."""
    if value is None or isinstance(value, (dict, list)):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8")
    return json.loads(value)

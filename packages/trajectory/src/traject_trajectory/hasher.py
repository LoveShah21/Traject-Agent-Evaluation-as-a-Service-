import hashlib
import json
from typing import List

from traject_schemas.events import CanonicalEvent


def compute_trajectory_hash(events: List[CanonicalEvent]) -> str:
    """Computes a deterministic SHA256 hash of the normalized event sequence."""
    hasher = hashlib.sha256()
    for event in events:
        element = {
            "type": event.event_type.value,
            "tool": event.tool_name or "",
            "name": event.name,
            "args": event.arguments or {},
            "status": "error" if event.error else "ok"
        }
        encoded = json.dumps(element, sort_keys=True, default=str).encode("utf-8")
        hasher.update(encoded)
    return hasher.hexdigest()

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field
from traject_schemas.events import CanonicalEvent

from .hasher import compute_trajectory_hash
from .normalizer import normalize_span_to_event


class SessionTrajectory(BaseModel):
    trace_id: str
    is_complete: bool
    events: List[CanonicalEvent]
    trajectory_hash: str
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    total_spans: int
    metadata: Dict[str, Any] = Field(default_factory=dict)


def _event_sort_key(event: CanonicalEvent) -> tuple:
    start_ns = event.start_time_ns
    if not start_ns:
        start_ns = int(round(event.timestamp.timestamp() * 1_000_000_000))
    return (start_ns, event.end_time_ns, event.span_id)


def reconstruct_trajectory(raw_spans: List[Dict[str, Any]]) -> SessionTrajectory:
    """Reconstructs an ordered canonical event trajectory from a collection of raw spans."""
    if not raw_spans:
        return SessionTrajectory(
            trace_id="",
            is_complete=False,
            events=[],
            trajectory_hash="",
            total_spans=0
        )

    # Extract trace_id
    trace_id = str(raw_spans[0].get("trace_id", ""))

    # Normalize all spans to CanonicalEvent
    normalized_events: List[CanonicalEvent] = [
        normalize_span_to_event(s) for s in raw_spans
    ]

    # Map span_id -> event and parent_id -> list of child events
    span_map = {e.span_id: e for e in normalized_events}
    children_map: Dict[Optional[str], List[CanonicalEvent]] = {}
    for event in normalized_events:
        children_map.setdefault(event.parent_span_id, []).append(event)

    # Find root spans (where parent_span_id is None, empty, or not in span_map)
    root_events: List[CanonicalEvent] = []
    for event in normalized_events:
        if not event.parent_span_id or event.parent_span_id not in span_map:
            root_events.append(event)

    # Deterministic sort for roots: nanosecond start time, end time, then span_id
    root_events.sort(key=_event_sort_key)

    # Reconstruct flattened DFS/topological ordering with deterministic sibling sort
    ordered_events: List[CanonicalEvent] = []
    visited = set()

    def traverse(event: CanonicalEvent):
        if event.span_id in visited:
            return
        visited.add(event.span_id)
        ordered_events.append(event)
        
        children = children_map.get(event.span_id, [])
        # Sibling deterministic sort
        children.sort(key=_event_sort_key)
        for child in children:
            traverse(child)

    for root in root_events:
        traverse(root)

    # Any unvisited spans (cycles or disconnected)
    for event in normalized_events:
        if event.span_id not in visited:
            ordered_events.append(event)
            visited.add(event.span_id)

    # Check completeness
    is_complete = True
    for event in normalized_events:
        if event.parent_span_id and event.parent_span_id not in span_map:
            # Missing parent span
            is_complete = False
            break

    traj_hash = compute_trajectory_hash(ordered_events)

    start_time = min((e.timestamp for e in ordered_events), default=None)
    end_time = max((e.timestamp for e in ordered_events), default=None)

    return SessionTrajectory(
        trace_id=trace_id,
        is_complete=is_complete,
        events=ordered_events,
        trajectory_hash=traj_hash,
        start_time=start_time,
        end_time=end_time,
        total_spans=len(raw_spans)
    )

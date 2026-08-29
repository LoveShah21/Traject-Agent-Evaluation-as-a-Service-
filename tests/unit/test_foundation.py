from datetime import datetime, timezone
import pytest
from httpx import ASGITransport, AsyncClient
from api.main import app
from traject_schemas.events import CanonicalEvent, EventType
from traject_schemas.evidence import EvidenceType, StructuredEvidence
from traject_trajectory.hasher import compute_trajectory_hash
from traject_trajectory.reconstruction import reconstruct_trajectory
from traject_regression.engine import detect_regression, Severity


def test_canonical_event_creation():
    now = datetime.now(timezone.utc)
    event = CanonicalEvent(
        event_id="span-123",
        trace_id="trace-abc",
        span_id="span-123",
        timestamp=now,
        event_type=EventType.TOOL_CALL,
        name="execute_calculator",
        tool_name="calculator",
        arguments={"expr": "40 + 2"},
        result={"answer": 42}
    )
    assert event.event_id == "span-123"
    assert event.event_type == EventType.TOOL_CALL
    assert event.arguments["expr"] == "40 + 2"


def test_trajectory_reconstruction_and_hash():
    now = datetime.now(timezone.utc)
    raw_spans = [
        {
            "span_id": "root",
            "trace_id": "t1",
            "parent_span_id": None,
            "name": "agent_run",
            "timestamp": now.isoformat(),
            "event_type": "AGENT_DECISION"
        },
        {
            "span_id": "child2",
            "trace_id": "t1",
            "parent_span_id": "root",
            "name": "calc",
            "tool_name": "calculator",
            "timestamp": now.isoformat(),
            "event_type": "TOOL_CALL",
            "tool_arguments": '{"expr": "10*2"}'
        },
        {
            "span_id": "child1",
            "trace_id": "t1",
            "parent_span_id": "root",
            "name": "search",
            "tool_name": "search",
            "timestamp": now.isoformat(),
            "event_type": "TOOL_CALL",
            "tool_arguments": '{"q": "query"}'
        }
    ]

    traj = reconstruct_trajectory(raw_spans)
    assert traj.trace_id == "t1"
    assert traj.is_complete is True
    assert len(traj.events) == 3
    # Sibling tie-breaker should place child1 before child2 if timestamps are equal
    assert traj.events[0].span_id == "root"
    assert traj.events[1].span_id == "child1"
    assert traj.events[2].span_id == "child2"
    assert len(traj.trajectory_hash) == 64


def test_regression_detection():
    baseline = [0.95, 0.92, 0.98, 0.91, 0.94, 0.96]
    candidate = [0.60, 0.65, 0.58, 0.62, 0.61, 0.59]

    result = detect_regression("trajectory_accuracy", baseline, candidate)
    assert result is not None
    assert result.is_regression is True
    assert result.severity in (Severity.HIGH, Severity.CRITICAL)
    assert result.absolute_delta < -0.3


@pytest.mark.asyncio
async def test_api_health_endpoint():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["service"] == "traject-api"

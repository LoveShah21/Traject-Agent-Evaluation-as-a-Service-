import json
import uuid
import pytest
from httpx import ASGITransport, AsyncClient
from api.main import app
from traject_trajectory.normalizer import parse_otlp_resource_spans
from reference_agent.runner import AgentRunner
from reference_agent.scenarios import run_scenario
from reference_agent.tracer import get_in_memory_exporter, setup_telemetry


def test_otlp_resource_spans_parser():
    otlp_sample = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "reference-agent"}},
                        {"key": "traject.project_id", "value": {"stringValue": "00000000-0000-0000-0000-000000000001"}}
                    ]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "agent_tracer", "version": "0.1.0"},
                        "spans": [
                            {
                                "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
                                "spanId": "00f067aa0ba902b7",
                                "name": "agent.session",
                                "kind": 1,
                                "startTimeUnixNano": "1724930000000000000",
                                "endTimeUnixNano": "1724930001000000000",
                                "attributes": [
                                    {"key": "traject.event_type", "value": {"stringValue": "AGENT_DECISION"}},
                                    {"key": "actor", "value": {"stringValue": "agent"}}
                                ],
                                "status": {"code": 1}
                            },
                            {
                                "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
                                "spanId": "5fb397be34d23b0f",
                                "parentSpanId": "00f067aa0ba902b7",
                                "name": "tool.calculator",
                                "kind": 3,
                                "startTimeUnixNano": "1724930000200000000",
                                "endTimeUnixNano": "1724930000300000000",
                                "attributes": [
                                    {"key": "tool.name", "value": {"stringValue": "calculator"}},
                                    {"key": "tool.arguments", "value": {"stringValue": "{\"expression\": \"10 * 5\"}"}},
                                    {"key": "tool.result", "value": {"stringValue": "{\"result\": 50}"}}
                                ],
                                "status": {"code": 1}
                            }
                        ]
                    }
                ]
            }
        ]
    }

    spans = parse_otlp_resource_spans(otlp_sample)
    assert len(spans) == 2
    root = spans[0]
    assert root["trace_id"] == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert root["span_id"] == "00f067aa0ba902b7"
    assert root["attributes"]["service.name"] == "reference-agent"
    assert root["attributes"]["traject.event_type"] == "AGENT_DECISION"

    child = spans[1]
    assert child["parent_span_id"] == "00f067aa0ba902b7"
    assert child["attributes"]["tool.name"] == "calculator"


@pytest.mark.asyncio
async def test_trace_ingestion_and_session_explorer_api():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        trace_id = "test_trace_" + uuid.uuid4().hex[:16]
        root_span_id = uuid.uuid4().hex[:16]
        child_span_id = uuid.uuid4().hex[:16]
        session_id = str(uuid.uuid4())

        payload = {
            "spans": [
                {
                    "trace_id": trace_id,
                    "span_id": root_span_id,
                    "parent_span_id": None,
                    "name": "agent.session",
                    "event_type": "AGENT_DECISION",
                    "timestamp": "2026-08-29T10:00:00Z",
                    "attributes": {
                        "traject.session_id": session_id,
                        "traject.case_id": "case_101",
                        "actor": "agent"
                    }
                },
                {
                    "trace_id": trace_id,
                    "span_id": child_span_id,
                    "parent_span_id": root_span_id,
                    "name": "tool.web_search",
                    "tool_name": "web_search",
                    "event_type": "TOOL_CALL",
                    "timestamp": "2026-08-29T10:00:01Z",
                    "tool_arguments": {"query": "Paris flights"},
                    "tool_result": {"count": 1},
                    "attributes": {
                        "actor": "agent"
                    }
                }
            ]
        }

        # 1. Ingest trace via POST /api/v1/traces/otlp
        ingest_res = await client.post("/api/v1/traces/otlp", json=payload)
        assert ingest_res.status_code == 200
        ingest_data = ingest_res.json()
        assert ingest_data["status"] == "INGESTED"
        assert ingest_data["span_count"] == 2
        assert trace_id in ingest_data["trace_ids"]

        # 2. List traces via GET /api/v1/traces
        traces_res = await client.get("/api/v1/traces")
        assert traces_res.status_code == 200
        traces_data = traces_res.json()
        assert any(t["trace_id"] == trace_id for t in traces_data["traces"])

        # 3. Get single trace via GET /api/v1/traces/{trace_id}
        single_trace_res = await client.get(f"/api/v1/traces/{trace_id}")
        assert single_trace_res.status_code == 200
        single_trace_data = single_trace_res.json()
        assert single_trace_data["metadata"]["trace_id"] == trace_id

        # 4. List sessions via GET /api/v1/sessions
        sessions_res = await client.get("/api/v1/sessions")
        assert sessions_res.status_code == 200
        sessions_data = sessions_res.json()
        assert any(s["id"] == session_id for s in sessions_data["sessions"])

        # 5. Session Explorer via GET /api/v1/sessions/{session_id}
        session_drill_res = await client.get(f"/api/v1/sessions/{session_id}")
        assert session_drill_res.status_code == 200
        session_drill = session_drill_res.json()
        assert session_drill["session"]["id"] == session_id
        assert session_drill["trajectory"]["trace_id"] == trace_id
        assert len(session_drill["trajectory"]["events"]) == 2
        assert session_drill["trajectory"]["events"][0]["name"] == "agent.session"
        assert session_drill["trajectory"]["events"][1]["tool_name"] == "web_search"
        assert len(session_drill["trajectory"]["trajectory_hash"]) == 64


@pytest.mark.asyncio
async def test_projects_and_agents_api():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. List Projects
        list_res = await client.get("/api/v1/projects")
        assert list_res.status_code == 200

        # 2. Create Project
        proj_slug = f"test-project-{uuid.uuid4().hex[:6]}"
        create_res = await client.post("/api/v1/projects", json={
            "name": "Test Project",
            "slug": proj_slug,
            "description": "Integration test project"
        })
        assert create_res.status_code == 200
        proj_data = create_res.json()
        project_id = proj_data["id"]

        # 3. Create Agent
        agent_res = await client.post(f"/api/v1/projects/{project_id}/agents", json={
            "name": "billing-agent",
            "description": "Agent for handling billing tasks"
        })
        assert agent_res.status_code == 200
        agent_data = agent_res.json()
        agent_id = agent_data["id"]

        # 4. Create Agent Version
        ver_res = await client.post(f"/api/v1/agents/{agent_id}/versions", json={
            "version": "v1.2.0",
            "commit_sha": "a1b2c3d4e5f6",
            "model_provider": "openai",
            "model_name": "gpt-4o"
        })
        assert ver_res.status_code == 200
        ver_data = ver_res.json()
        assert ver_data["version"] == "v1.2.0"


@pytest.mark.asyncio
async def test_reference_agent_trace_pipeline_e2e():
    """End-to-end test: Reference agent runs scenario -> spans serialized -> ingested via API -> session reconstructed."""
    setup_telemetry(use_in_memory=True)
    exporter = get_in_memory_exporter()
    exporter.clear()

    runner = AgentRunner()
    exec_result = run_scenario("booking_standard", runner)
    trace_id = exec_result["trace_id"]
    session_id = exec_result["session_id"]

    raw_spans = exporter.get_finished_spans()
    assert len(raw_spans) >= 5

    # Format spans into OTLP payload
    otlp_spans = []
    for s in raw_spans:
        otlp_spans.append({
            "traceId": format(s.context.trace_id, "032x"),
            "spanId": format(s.context.span_id, "016x"),
            "parentSpanId": format(s.parent.span_id, "016x") if s.parent else "",
            "name": s.name,
            "kind": int(s.kind.value),
            "startTimeUnixNano": str(s.start_time),
            "endTimeUnixNano": str(s.end_time),
            "attributes": [
                {"key": k, "value": {"stringValue": str(v)}} for k, v in s.attributes.items()
            ],
            "status": {"code": int(s.status.status_code.value)}
        })

    payload = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "traject-reference-agent"}},
                        {"key": "traject.session_id", "value": {"stringValue": session_id}}
                    ]
                },
                "scopeSpans": [
                    {
                        "spans": otlp_spans
                    }
                ]
            }
        ]
    }

    # Ingest through REST API
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        ingest_res = await client.post("/api/v1/traces/otlp", json=payload)
        assert ingest_res.status_code == 200
        assert ingest_res.json()["status"] == "INGESTED"

        # Verify session reconstruction in session explorer
        session_res = await client.get(f"/api/v1/sessions/{session_id}")
        assert session_res.status_code == 200
        session_data = session_res.json()
        assert session_data["trajectory"]["trace_id"] == trace_id
        assert session_data["is_complete"] is True
        assert len(session_data["trajectory"]["events"]) >= 5

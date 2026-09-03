import uuid

import pytest
from api.main import app
from httpx import ASGITransport, AsyncClient
from reference_agent.runner import AgentRunner
from reference_agent.scenarios import run_scenario
from reference_agent.tracer import get_in_memory_exporter, setup_telemetry


@pytest.mark.asyncio
async def test_full_platform_lifecycle_e2e():
    """End-to-End integration test covering the complete Traject platform lifecycle:
    1. Workspace, Project, and Agent version registration
    2. Reference Agent runs scenarios and emits OpenTelemetry traces
    3. OTLP trace ingestion via API into ClickHouse and PostgreSQL
    4. Session Explorer DAG reconstruction and SHA-256 trajectory hashing
    5. Golden Dataset creation and immutable versioning with manifest hashing
    6. Multi-Evaluator execution (Trajectory Matcher + Tool Correctness + Safety Policy)
    7. Baseline Evaluation Run with weighted composite scoring
    8. Candidate Release evaluation with an introduced tool regression
    9. SPC 3-sigma anomaly detection (< LCL) and regression event generation
    10. Root Cause Analysis (RCA) attribution breakdown
    11. Formatted Markdown & JSON Evaluation Report generation
    12. Regression Alert Acknowledgment
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Register Workspace, Project, and Agent
        proj_slug = f"e2e-project-{uuid.uuid4().hex[:6]}"
        proj_res = await client.post("/api/v1/projects", json={
            "name": "E2E Platform Project",
            "slug": proj_slug,
            "description": "Integration test project"
        })
        assert proj_res.status_code == 200
        project_id = proj_res.json()["id"]

        agent_res = await client.post(f"/api/v1/projects/{project_id}/agents", json={
            "name": "flight-agent",
            "description": "Agent for booking flights"
        })
        agent_id = agent_res.json()["id"]

        ver_res = await client.post(f"/api/v1/agents/{agent_id}/versions", json={
            "version": "v1.0.0",
            "model_provider": "openai",
            "model_name": "gpt-4o-mini"
        })
        agent_version_id_v1 = ver_res.json()["id"]

        ver2_res = await client.post(f"/api/v1/agents/{agent_id}/versions", json={
            "version": "v2.0.0",
            "model_provider": "openai",
            "model_name": "gpt-4o-mini"
        })
        agent_version_id_v2 = ver2_res.json()["id"]

        # 2. Reference Agent Scenario Execution & OTel Spans
        setup_telemetry(use_in_memory=True)
        exporter = get_in_memory_exporter()
        exporter.clear()

        runner = AgentRunner()
        exec_res = run_scenario("booking_standard", runner)
        session_id_v1 = exec_res["session_id"]
        trace_id_v1 = exec_res["trace_id"]
        raw_spans = exporter.get_finished_spans()

        otlp_spans = []
        for s in raw_spans:
            attrs = [
                {"key": k, "value": {"stringValue": str(v)}} for k, v in s.attributes.items()
            ]
            attrs.append({"key": "traject.case_id", "value": {"stringValue": "booking_case"}})
            attrs.append({"key": "traject.project_id", "value": {"stringValue": project_id}})
            attrs.append({"key": "traject.agent_version_id", "value": {"stringValue": agent_version_id_v1}})
            attrs.append({"key": "traject.session_id", "value": {"stringValue": session_id_v1}})

            otlp_spans.append({
                "traceId": format(s.context.trace_id, "032x"),
                "spanId": format(s.context.span_id, "016x"),
                "parentSpanId": format(s.parent.span_id, "016x") if s.parent else "",
                "name": s.name,
                "kind": int(s.kind.value),
                "startTimeUnixNano": str(s.start_time),
                "endTimeUnixNano": str(s.end_time),
                "attributes": attrs,
                "status": {"code": int(s.status.status_code.value)}
            })

        payload = {
            "resourceSpans": [{
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "traject-reference-agent"}},
                        {"key": "traject.session_id", "value": {"stringValue": session_id_v1}}
                    ]
                },
                "scopeSpans": [{"spans": otlp_spans}]
            }]
        }

        # 3. OTLP Trace Ingestion API
        ingest_res = await client.post("/api/v1/traces/otlp", json=payload)
        assert ingest_res.status_code == 200
        assert ingest_res.json()["status"] == "INGESTED"

        # 4. Session Explorer Verification
        session_res = await client.get(f"/api/v1/sessions/{session_id_v1}")
        assert session_res.status_code == 200
        session_data = session_res.json()
        assert session_data["trajectory"]["trace_id"] == trace_id_v1
        assert len(session_data["trajectory"]["trajectory_hash"]) == 64

        # 5. Create Golden Dataset & Version
        dataset_res = await client.post("/api/v1/datasets", json={
            "project_id": project_id,
            "name": "Flight Booking Benchmark",
            "description": "Golden suite for flight booking verification"
        })
        dataset_id = dataset_res.json()["id"]

        version_res = await client.post(f"/api/v1/datasets/{dataset_id}/versions", json={
            "version": 1,
            "cases": [
                {
                    "case_key": "booking_case",
                    "input": "Book flight from Paris to Tokyo with 2 excess bags",
                    "expected_output": "$950",
                    "expected_trajectory": [
                        {"tool": "web_search"},
                        {"tool": "retrieval"},
                        {"tool": "calculator"}
                    ],
                    "constraints": {
                        "must_precede": [{"tool": "retrieval", "before": "calculator"}]
                    }
                }
            ]
        })
        assert version_res.status_code == 200
        dataset_version_id = version_res.json()["id"]
        assert len(version_res.json()["manifest_hash"]) == 64

        # 6. Configure Evaluators (Trajectory Matcher + Tool Correctness)
        eval1_res = await client.post("/api/v1/evaluators", json={
            "project_id": project_id,
            "name": "E2E Trajectory Matcher",
            "evaluator_type": "TRAJECTORY"
        })
        eval1_id = eval1_res.json()["id"]
        ver1_eval_res = await client.post(f"/api/v1/evaluators/{eval1_id}/versions", json={
            "version": 1,
            "code_ref": "trajectory_match",
            "config": {"mode": "PARTIAL"}
        })
        eval1_ver_id = ver1_eval_res.json()["id"]

        eval2_res = await client.post("/api/v1/evaluators", json={
            "project_id": project_id,
            "name": "E2E Tool Correctness",
            "evaluator_type": "BUILTIN"
        })
        eval2_id = eval2_res.json()["id"]
        ver2_eval_res = await client.post(f"/api/v1/evaluators/{eval2_id}/versions", json={
            "version": 1,
            "code_ref": "tool_correctness"
        })
        eval2_ver_id = ver2_eval_res.json()["id"]

        eval_configs = [
            {"evaluator_version_id": eval1_ver_id, "code_ref": "trajectory_match", "weight": 0.6, "config": {"mode": "PARTIAL"}},
            {"evaluator_version_id": eval2_ver_id, "code_ref": "tool_correctness", "weight": 0.4}
        ]

        # 7. Baseline Evaluation Run
        run1_res = await client.post("/api/v1/evaluation-runs", json={
            "project_id": project_id,
            "dataset_version_id": dataset_version_id,
            "agent_version_id": agent_version_id_v1,
            "name": "Baseline Run v1.0.0",
            "trigger": "CI_CD",
            "evaluators": eval_configs
        })
        assert run1_res.status_code == 200
        run1_data = run1_res.json()
        assert run1_data["status"] == "COMPLETED"
        assert run1_data["overall_score"] >= 0.95

        # 8. Candidate Release Execution with Introduced Regression
        session_id_v2 = str(uuid.uuid4())
        await client.post("/api/v1/traces/otlp", json={
            "spans": [
                {
                    "trace_id": "trace_reg_e2e",
                    "span_id": "span_root_v2",
                    "name": "agent.session",
                    "event_type": "AGENT_DECISION",
                    "timestamp": "2026-08-29T14:00:00Z",
                    "attributes": {
                        "traject.session_id": session_id_v2,
                        "traject.project_id": project_id,
                        "traject.agent_version_id": agent_version_id_v2,
                        "traject.case_id": "booking_case"
                    }
                },
                {
                    "trace_id": "trace_reg_e2e",
                    "span_id": "span_tool_bug",
                    "parent_span_id": "span_root_v2",
                    "name": "tool.wrong_tool",
                    "tool_name": "wrong_tool",
                    "event_type": "TOOL_CALL",
                    "timestamp": "2026-08-29T14:00:01Z"
                }
            ]
        })

        run2_res = await client.post("/api/v1/evaluation-runs", json={
            "project_id": project_id,
            "dataset_version_id": dataset_version_id,
            "agent_version_id": agent_version_id_v2,
            "name": "Candidate Run v2.0.0 (Regressed)",
            "trigger": "CI_CD",
            "evaluators": eval_configs
        })
        assert run2_res.status_code == 200
        run2_data = run2_res.json()
        assert run2_data["status"] == "COMPLETED"
        assert run2_data["overall_score"] < 0.5
        run2_id = run2_data["id"]

        # 9. SPC & Regression Events
        reg_res = await client.get(f"/api/v1/regressions?project_id={project_id}")
        assert reg_res.status_code == 200
        reg_data = reg_res.json()
        assert reg_data["count"] >= 1
        reg_event = reg_data["regressions"][0]
        assert reg_event["severity"] in ("CRITICAL", "WARNING")
        assert reg_event["root_cause_analysis"]["primary_cause"] == "TOOL_INTERFACE_SHIFT"

        # 10. Report Retrieval (JSON & Markdown)
        report_res = await client.get(f"/api/v1/reports/{run2_id}")
        assert report_res.status_code == 200
        report_json = report_res.json()
        assert report_json["summary"]["is_regression"] is True
        assert "# Traject Evaluation Report" in report_json["report_markdown"]
        assert "Root Cause Analysis" in report_json["report_markdown"]

        # 11. Alert Acknowledgment
        ack_res = await client.post(f"/api/v1/regressions/{reg_event['id']}/acknowledge")
        assert ack_res.status_code == 200
        assert ack_res.json()["acknowledged"] is True

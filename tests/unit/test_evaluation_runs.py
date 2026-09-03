import uuid
from datetime import datetime, timezone

import pytest
from api.main import app
from httpx import ASGITransport, AsyncClient
from traject_evaluator_sdk.evaluators import LLMJudgeEvaluator
from traject_schemas.evaluators import ResultStatus
from traject_schemas.events import CanonicalEvent, EventType
from traject_trajectory.reconstruction import SessionTrajectory


@pytest.mark.asyncio
async def test_llm_judge_evaluator():
    judge = LLMJudgeEvaluator(config={
        "rubric": {
            "criteria": [
                {"name": "relevance", "description": "Answers user question", "weight": 0.5},
                {"name": "faithfulness", "description": "Aligns with tool outputs", "weight": 0.5}
            ]
        }
    })

    now = datetime.now(timezone.utc)
    trajectory = SessionTrajectory(
        trace_id="t-judge",
        is_complete=True,
        events=[
            CanonicalEvent(
                event_id="span-tool",
                trace_id="t-judge",
                span_id="s-tool",
                timestamp=now,
                event_type=EventType.TOOL_CALL,
                name="tool.calculator",
                tool_name="calculator",
                arguments={"expression": "10 * 5"},
                result={"result": 50}
            ),
            CanonicalEvent(
                event_id="span-llm",
                trace_id="t-judge",
                span_id="s-llm",
                timestamp=now,
                event_type=EventType.LLM_CALL,
                name="llm.synthesis",
                result="The total calculated price is $50."
            )
        ],
        trajectory_hash="judgehash",
        total_spans=2
    )

    result = await judge.evaluate(
        trajectory,
        reference={
            "input": "Calculate 10 * 5",
            "expected_output": "$50"
        }
    )

    assert result.status == ResultStatus.PASSED
    assert result.score >= 0.8
    assert result.metadata["confidence"] >= 0.8
    assert "criterion_scores" in result.metadata
    assert result.metadata["criterion_scores"]["relevance"] == 1.0


@pytest.mark.asyncio
async def test_full_evaluation_run_e2e():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        project_id = str(uuid.uuid4())
        agent_version_id = str(uuid.uuid4())
        session_id = str(uuid.uuid4())
        trace_id = "trace_" + uuid.uuid4().hex[:16]

        # 1. Ingest a trace session
        trace_payload = {
            "spans": [
                {
                    "trace_id": trace_id,
                    "span_id": "root_span",
                    "parent_span_id": None,
                    "name": "agent.session",
                    "event_type": "AGENT_DECISION",
                    "timestamp": "2026-08-29T11:00:00Z",
                    "attributes": {
                        "traject.session_id": session_id,
                        "traject.project_id": project_id,
                        "traject.agent_version_id": agent_version_id,
                        "traject.case_id": "flight_paris_1"
                    }
                },
                {
                    "trace_id": trace_id,
                    "span_id": "span_tool",
                    "parent_span_id": "root_span",
                    "name": "tool.web_search",
                    "tool_name": "web_search",
                    "event_type": "TOOL_CALL",
                    "timestamp": "2026-08-29T11:00:01Z",
                    "tool_arguments": {"query": "Paris flight"},
                    "tool_result": {"price": 950},
                    "attributes": {"actor": "agent"}
                }
            ]
        }
        await client.post("/api/v1/traces/otlp", json=trace_payload)

        # 2. Create Dataset & Version
        dataset_res = await client.post("/api/v1/datasets", json={
            "project_id": project_id,
            "name": "Eval Run Dataset",
            "description": "Dataset for E2E Evaluation Run testing"
        })
        dataset_id = dataset_res.json()["id"]

        version_res = await client.post(f"/api/v1/datasets/{dataset_id}/versions", json={
            "version": 1,
            "description": "v1 golden",
            "cases": [
                {
                    "case_key": "flight_paris_1",
                    "input": "Find flight to Paris",
                    "expected_output": "Paris flight",
                    "expected_trajectory": [
                        {"tool": "web_search"}
                    ]
                }
            ]
        })
        dataset_version_id = version_res.json()["id"]

        # 3. Create Evaluators
        eval1_res = await client.post("/api/v1/evaluators", json={
            "project_id": project_id,
            "name": "E2E Trajectory Evaluator",
            "evaluator_type": "TRAJECTORY"
        })
        eval1_id = eval1_res.json()["id"]

        eval1_ver_res = await client.post(f"/api/v1/evaluators/{eval1_id}/versions", json={
            "version": 1,
            "code_ref": "trajectory_match",
            "config": {"mode": "PARTIAL"}
        })
        eval1_ver_id = eval1_ver_res.json()["id"]

        eval2_res = await client.post("/api/v1/evaluators", json={
            "project_id": project_id,
            "name": "E2E Tool Correctness Evaluator",
            "evaluator_type": "BUILTIN"
        })
        eval2_id = eval2_res.json()["id"]

        eval2_ver_res = await client.post(f"/api/v1/evaluators/{eval2_id}/versions", json={
            "version": 1,
            "code_ref": "tool_correctness"
        })
        eval2_ver_id = eval2_ver_res.json()["id"]

        # 4. Trigger Evaluation Run with weights: (Trajectory: 0.6, ToolCorrectness: 0.4)
        run_res = await client.post("/api/v1/evaluation-runs", json={
            "project_id": project_id,
            "dataset_version_id": dataset_version_id,
            "agent_version_id": agent_version_id,
            "name": "Sprint 42 Evaluation Benchmark",
            "trigger": "CI_CD",
            "evaluators": [
                {
                    "evaluator_version_id": eval1_ver_id,
                    "code_ref": "trajectory_match",
                    "weight": 0.6,
                    "config": {"mode": "PARTIAL"}
                },
                {
                    "evaluator_version_id": eval2_ver_id,
                    "code_ref": "tool_correctness",
                    "weight": 0.4
                }
            ]
        })
        assert run_res.status_code == 200
        run_data = run_res.json()
        assert run_data["status"] == "COMPLETED"
        assert run_data["overall_score"] is not None
        assert run_data["overall_score"] >= 0.9
        run_id = run_data["id"]

        # 5. Query Run Details
        get_run_res = await client.get(f"/api/v1/evaluation-runs/{run_id}")
        assert get_run_res.status_code == 200
        assert get_run_res.json()["id"] == run_id

        # 6. Query Run Results & Evidence
        results_res = await client.get(f"/api/v1/evaluation-runs/{run_id}/results")
        assert results_res.status_code == 200
        results_data = results_res.json()
        assert results_data["count"] == 2  # 2 evaluators * 1 case = 2 results
        assert all(r["status"] == "PASSED" for r in results_data["results"])

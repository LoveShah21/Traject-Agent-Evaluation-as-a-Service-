import json
import uuid
from unittest.mock import AsyncMock

import pytest
from api.config import settings
from api.core.database import db_manager
from api.main import app
from httpx import ASGITransport, AsyncClient
from worker.config import worker_settings
from worker.tasks.eval_tasks import process_eval_stream_message


@pytest.mark.asyncio
async def test_post_evaluation_runs_returns_202_pending_and_enqueues(monkeypatch):
    fake_redis = AsyncMock()
    monkeypatch.setattr(db_manager, "redis_client", fake_redis)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        project_id = str(uuid.uuid4())
        dataset_version_id = str(uuid.uuid4())
        agent_version_id = str(uuid.uuid4())
        eval_ver_id = str(uuid.uuid4())

        payload = {
            "project_id": project_id,
            "dataset_version_id": dataset_version_id,
            "agent_version_id": agent_version_id,
            "name": "Async Test Run",
            "evaluators": [{"evaluator_version_id": eval_ver_id, "code_ref": "trajectory_match"}],
        }
        res = await client.post(
            "/api/v1/evaluation-runs",
            json=payload,
            headers={"Idempotency-Key": "idem-key-123"},
        )
        assert res.status_code == 202
        data = res.json()
        assert data["status"] == "PENDING"
        fake_redis.xadd.assert_awaited_once()
        stream_arg, fields_arg = fake_redis.xadd.call_args.args
        assert stream_arg == settings.REDIS_EVAL_STREAM_KEY
        assert fields_arg["run_id"] == data["id"]

        # Idempotent retry returns the same run without re-enqueuing
        res2 = await client.post(
            "/api/v1/evaluation-runs",
            json=payload,
            headers={"Idempotency-Key": "idem-key-123"},
        )
        assert res2.status_code == 202
        assert res2.json()["id"] == data["id"]
        assert fake_redis.xadd.await_count == 1


@pytest.mark.asyncio
async def test_worker_retries_and_dead_letters_failed_eval(monkeypatch):
    from api.services.evaluation_service import evaluation_service

    fake_redis = AsyncMock()
    monkeypatch.setattr(db_manager, "redis_client", fake_redis)
    monkeypatch.setattr(worker_settings, "MAX_EVAL_RETRIES", 2)

    async def always_fail(**kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(evaluation_service, "execute_evaluation_run", always_fail)

    msg = {
        "run_id": str(uuid.uuid4()),
        "project_id": str(uuid.uuid4()),
        "dataset_version_id": str(uuid.uuid4()),
        "agent_version_id": str(uuid.uuid4()),
        "evaluators": json.dumps([]),
        "attempt": "1",
    }
    await process_eval_stream_message(msg)
    assert fake_redis.xadd.await_count == 1
    retry_stream, retry_fields = fake_redis.xadd.call_args.args
    assert retry_stream == worker_settings.REDIS_EVAL_STREAM_KEY
    assert retry_fields["attempt"] == "2"

    # Second attempt exceeds MAX_EVAL_RETRIES -> dead-lettered
    fake_redis.xadd.reset_mock()
    msg["attempt"] = "2"
    await process_eval_stream_message(msg)
    assert fake_redis.xadd.await_count == 1
    dlq_stream, dlq_fields = fake_redis.xadd.call_args.args
    assert dlq_stream == worker_settings.REDIS_EVAL_DLQ_KEY
    assert dlq_fields["run_id"] == msg["run_id"]
    assert "boom" in dlq_fields["error"]


@pytest.mark.asyncio
async def test_comparisons_sessions_alerts_and_csv_export():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        project_id = str(uuid.uuid4())
        agent_ver_1 = str(uuid.uuid4())
        agent_ver_2 = str(uuid.uuid4())

        # Ingest 2 traces
        for tid, ver, tool in [
            ("t_async_1", agent_ver_1, "calculator"),
            ("t_async_2", agent_ver_2, "wrong_tool"),
        ]:
            await client.post("/api/v1/traces/otlp", json={
                "spans": [
                    {
                        "trace_id": tid,
                        "span_id": f"s_{tid}",
                        "name": "agent.session",
                        "event_type": "AGENT_DECISION",
                        "timestamp": "2026-08-29T12:00:00Z",
                        "attributes": {
                            "traject.project_id": project_id,
                            "traject.agent_version_id": ver,
                            "traject.case_id": "case_1",
                        },
                    },
                    {
                        "trace_id": tid,
                        "span_id": f"s_{tid}_tool",
                        "parent_span_id": f"s_{tid}",
                        "name": f"tool.{tool}",
                        "tool_name": tool,
                        "event_type": "TOOL_CALL",
                        "timestamp": "2026-08-29T12:00:01Z",
                    },
                ]
            })

        ds_res = await client.post("/api/v1/datasets", json={"project_id": project_id, "name": "Async DS"})
        ds_id = ds_res.json()["id"]
        ver_res = await client.post(f"/api/v1/datasets/{ds_id}/versions", json={
            "version": 1,
            "cases": [{"case_key": "case_1", "input": "2+2", "expected_trajectory": [{"tool": "calculator"}]}],
        })
        ds_ver_id = ver_res.json()["id"]

        ev_res = await client.post("/api/v1/evaluators", json={
            "project_id": project_id,
            "name": "Traj",
            "evaluator_type": "DETERMINISTIC",
        })
        ev_ver_res = await client.post(f"/api/v1/evaluators/{ev_res.json()['id']}/versions", json={
            "version": 1,
            "code_ref": "trajectory_match",
        })
        ev_ver_id = ev_ver_res.json()["id"]

        run1 = (await client.post("/api/v1/evaluation-runs", json={
            "project_id": project_id,
            "dataset_version_id": ds_ver_id,
            "agent_version_id": agent_ver_1,
            "name": "Base",
            "evaluators": [{"evaluator_version_id": ev_ver_id, "code_ref": "trajectory_match"}],
        })).json()
        run2 = (await client.post("/api/v1/evaluation-runs", json={
            "project_id": project_id,
            "dataset_version_id": ds_ver_id,
            "agent_version_id": agent_ver_2,
            "name": "Cand",
            "evaluators": [{"evaluator_version_id": ev_ver_id, "code_ref": "trajectory_match"}],
        })).json()

        # GET /runs/{id}/sessions
        sess_res = await client.get(f"/api/v1/runs/{run2['id']}/sessions")
        assert sess_res.status_code == 200
        assert sess_res.json()["count"] == 1
        assert sess_res.json()["sessions"][0]["status"] == "FAILED"

        # POST /comparisons
        comp_res = await client.post("/api/v1/comparisons", json={
            "baseline_run_id": run1["id"],
            "candidate_run_id": run2["id"],
        })
        assert comp_res.status_code == 200
        comp_data = comp_res.json()
        assert comp_data["comparison"]["mean_delta"] < 0
        assert len(comp_data["case_diffs"]) == 1

        # GET /alerts
        alerts_res = await client.get(f"/api/v1/alerts?project_id={project_id}")
        assert alerts_res.status_code == 200
        assert alerts_res.json()["count"] >= 1

        # GET /reports/{id}?format=csv
        csv_res = await client.get(f"/api/v1/reports/{run2['id']}?format=csv")
        assert csv_res.status_code == 200
        assert "text/csv" in csv_res.headers["content-type"]
        assert "case_1" in csv_res.text

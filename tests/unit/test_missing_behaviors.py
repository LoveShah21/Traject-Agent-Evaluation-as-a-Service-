import json
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest


@pytest.mark.asyncio
async def test_stored_llm_judge_version_runs_mocked_provider(monkeypatch):
    from api.services.dataset_service import dataset_service
    from api.services.evaluation_service import (
        _MEM_EVALUATOR_VERSIONS,
        _MEM_EVALUATORS,
        evaluation_service,
    )
    from api.services.trace_service import trace_service

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-stored-version")
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps({
                                "score": 0.92,
                                "passed": True,
                                "reasoning": "Stored version rubric satisfied.",
                            })
                        }
                    }
                ]
            },
        )

    mock_transport = httpx.MockTransport(handler)
    orig_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = mock_transport
        return orig_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", patched_client)

    proj_id = uuid.uuid4()
    agent_ver_id = uuid.uuid4()
    ev_id = str(uuid.uuid4())
    ev_ver_id = str(uuid.uuid4())
    _MEM_EVALUATORS[ev_id] = {
        "id": ev_id,
        "project_id": str(proj_id),
        "name": "Custom Stored Judge",
        "evaluator_type": "LLM_JUDGE",
        "is_builtin": False,
    }
    _MEM_EVALUATOR_VERSIONS[ev_ver_id] = {
        "id": ev_ver_id,
        "evaluator_id": ev_id,
        "version": 1,
        "code_ref": "llm_judge",
        "model_provider": "openai",
        "model_name": "gpt-4o-stored-check",
        "temperature": 0.1,
        "prompt_template": "Stored prompt ({rubric}): {output}",
        "rubric": {"criteria": [{"name": "accuracy", "weight": 1.0, "criterion": "Check accuracy"}]},
        "config": {"require_real_judge": True},
    }

    ds = await dataset_service.create_dataset(proj_id, "judge-ds")
    dv = await dataset_service.create_dataset_version(
        uuid.UUID(ds["id"]),
        1,
        cases=[{"case_key": "jc1", "input": "Say hello", "expected_output": "Hello"}],
    )
    now = datetime.now(timezone.utc)
    await trace_service.process_and_store_spans([{
        "trace_id": "t-judge-stored",
        "span_id": "s-judge-stored",
        "name": "llm.chat",
        "start_time": now,
        "end_time": now,
        "duration_ms": 20,
        "attributes": {
            "traject.project_id": str(proj_id),
            "traject.agent_version_id": str(agent_ver_id),
            "traject.case_id": "jc1",
            "gen_ai.system": "openai",
            "gen_ai.completion": "Hello there!",
        },
    }])

    run = await evaluation_service.trigger_evaluation_run(
        project_id=proj_id,
        dataset_version_id=uuid.UUID(dv["id"]),
        agent_version_id=agent_ver_id,
        evaluator_configs=[{"evaluator_version_id": ev_ver_id, "weight": 1.0}],
        name="stored-judge-run",
    )
    assert run["status"] == "COMPLETED"
    assert abs(float(run["overall_score"]) - 0.92) < 1e-4
    assert len(calls) == 1
    assert calls[0]["model"] == "gpt-4o-stored-check"
    assert calls[0]["temperature"] == 0.1


@pytest.mark.asyncio
async def test_retry_does_not_duplicate_results_and_ambiguous_input_stays_unmatched():
    from api.services.dataset_service import dataset_service
    from api.services.evaluation_service import evaluation_service
    from api.services.trace_service import trace_service

    proj_id = uuid.uuid4()
    agent_ver_id = uuid.uuid4()
    ds = await dataset_service.create_dataset(proj_id, "ambig-ds")
    dv = await dataset_service.create_dataset_version(
        uuid.UUID(ds["id"]),
        1,
        cases=[{"case_key": "ambig_case", "input": "Check order status", "expected_output": "Shipped"}],
    )
    now = datetime.now(timezone.utc)
    # Two different sessions with identical input and NO traject.case_id -> ambiguous -> must stay unmatched
    for idx in range(2):
        await trace_service.process_and_store_spans([{
            "trace_id": f"t-ambig-{idx}",
            "span_id": f"s-ambig-{idx}",
            "name": "llm.chat",
            "start_time": now,
            "end_time": now,
            "duration_ms": 15,
            "attributes": {
                "traject.project_id": str(proj_id),
                "traject.agent_version_id": str(agent_ver_id),
                "gen_ai.system": "openai",
                "input.text": "Check order status",
                "gen_ai.completion": "Shipped",
            },
        }])

    run = await evaluation_service.trigger_evaluation_run(
        project_id=proj_id,
        dataset_version_id=uuid.UUID(dv["id"]),
        agent_version_id=agent_ver_id,
        evaluator_configs=[{"evaluator_version_id": str(uuid.uuid4()), "code_ref": "exact_match", "weight": 1.0}],
        name="ambig-run",
    )
    assert run["summary"]["matched_sessions_count"] == 0
    assert run["summary"]["unmatched_sessions_count"] == 2
    results_first = await evaluation_service.get_run_results(run["id"])
    assert len(results_first) == 1
    assert results_first[0]["status"] == "SKIPPED"

    # Retry the same run_id -> must not duplicate results
    await evaluation_service.execute_evaluation_run(
        run_id=uuid.UUID(run["id"]),
        dataset_version_id=uuid.UUID(dv["id"]),
        agent_version_id=agent_ver_id,
        evaluator_configs=[{"evaluator_version_id": str(uuid.uuid4()), "code_ref": "exact_match", "weight": 1.0}],
    )
    results_retry = await evaluation_service.get_run_results(run["id"])
    assert len(results_retry) == 1


@pytest.mark.asyncio
async def test_failed_trace_batch_retries_and_dead_letters(monkeypatch):
    from api.core import database as api_database
    from worker.tasks import trace_tasks

    mock_redis = MagicMock()
    mock_redis.xadd = AsyncMock()
    monkeypatch.setattr(api_database.db_manager, "redis_client", mock_redis)

    async def boom(_spans):
        raise RuntimeError("ClickHouse down")

    monkeypatch.setattr(trace_tasks.trace_service, "process_and_store_spans", boom)

    payload = json.dumps({"spans": [{"trace_id": "t1", "span_id": "s1", "name": "test"}]})

    # Attempt 1 -> re-enqueues attempt 2 to REDIS_STREAM_KEY
    await trace_tasks.process_trace_stream_message({"payload": payload, "attempt": "1"})
    assert mock_redis.xadd.call_count == 1
    assert mock_redis.xadd.call_args[0][0] == "traject:traces:stream"
    assert mock_redis.xadd.call_args[0][1]["attempt"] == "2"

    # Attempt 3 (MAX_EVAL_RETRIES) -> dead-letters to traject:traces:dlq
    mock_redis.xadd.reset_mock()
    await trace_tasks.process_trace_stream_message({"payload": payload, "attempt": "3"})
    assert mock_redis.xadd.call_count == 1
    assert mock_redis.xadd.call_args[0][0] == "traject:traces:dlq"


def test_worker_xautoclaim_uses_idle_threshold_to_not_steal_running_jobs():
    from pathlib import Path

    worker_src = Path("apps/worker/src/worker/main.py").read_text(encoding="utf-8")
    assert "xautoclaim(" in worker_src
    assert "min_idle_time=60000" in worker_src

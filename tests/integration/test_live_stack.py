"""End-to-end tests against the running docker-compose stack.

Covers the full path the platform is supposed to support:

    reference agent -> OTel Collector -> API -> Postgres + ClickHouse
                    -> session reconstruction
                    -> dataset version (JSONB round-trip)
                    -> evaluation run with a deliberate mismatch
                    -> structured evidence
                    -> regression detection
                    -> outbound webhook

Nothing here is mocked and nothing falls back to an in-memory store: every
assertion reads from the real Postgres, ClickHouse or HTTP surface.
"""
import time
import uuid

import httpx
import pytest
from _settings import CLICKHOUSE_URL, OTLP_ENDPOINT, PROPAGATION_TIMEOUT_SECONDS

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

BOOKING_INPUT = "Find flight from Paris to Tokyo and calculate total cost with 2 excess bags."
FULL_PLAN = [
    {"tool": "web_search", "args": {"query": "flight Paris Tokyo airline"}},
    {"tool": "retrieval", "args": {"query": "excess baggage fee", "collection": "flight_policies"}},
    {"tool": "calculator", "args": {"expression": "850 + (2 * 50)"}},
]
DEGRADED_PLAN = [{"tool": "web_search", "args": {"query": "flight Paris Tokyo airline"}}]


# ── helpers ─────────────────────────────────────────────────────────────────

def emit_trace(project_id: str, agent_version_id: str, case_id: str, plan_steps) -> str:
    """Runs the real reference agent, exporting OTLP to the live collector.

    Spans carry current timestamps, so ClickHouse's 90-day TTL cannot silently
    drop them the way it drops the backdated fixture in benchmarks/traces/.
    """
    from reference_agent import config as agent_config_module
    from reference_agent.runner import AgentRunner
    from reference_agent.tracer import setup_telemetry

    agent_config_module.agent_config.PROJECT_ID = project_id
    agent_config_module.agent_config.AGENT_VERSION_ID = agent_version_id
    setup_telemetry(endpoint=OTLP_ENDPOINT)

    result = AgentRunner().execute_session(
        BOOKING_INPUT,
        case_id=case_id,
        project_id=project_id,
        agent_version_id=agent_version_id,
        plan_steps=plan_steps,
    )
    return result["trace_id"]


async def wait_for(coro_factory, predicate, timeout: float = PROPAGATION_TIMEOUT_SECONDS):
    """Polls until `predicate` holds, then returns the value (None on timeout)."""
    deadline = time.time() + timeout
    value = None
    while time.time() < deadline:
        value = await coro_factory()
        if predicate(value):
            return value
        time.sleep(0.5)
    return value


def clickhouse_span_count(trace_id: str) -> int:
    res = httpx.post(
        CLICKHOUSE_URL,
        content=f"SELECT count(*) FROM traject.spans WHERE trace_id = '{trace_id}'",
        timeout=20,
    )
    res.raise_for_status()
    return int(res.text.strip())


async def provision_project(client: httpx.AsyncClient, slug_suffix: str) -> dict:
    """Creates an isolated project + agent + two agent versions over the API."""
    suffix = f"{slug_suffix}-{uuid.uuid4().hex[:8]}"

    res = await client.post(
        "/api/v1/projects",
        json={"name": f"Integration {suffix}", "slug": f"it-{suffix}"},
    )
    res.raise_for_status()
    project_id = res.json()["id"]

    res = await client.post(
        f"/api/v1/projects/{project_id}/agents", json={"name": "booking-agent"}
    )
    res.raise_for_status()
    agent_id = res.json()["id"]

    versions = []
    for version in ("v1.0.0", "v2.0.0"):
        res = await client.post(
            f"/api/v1/agents/{agent_id}/versions",
            json={"version": version, "model_provider": "openai", "model_name": "gpt-4o-mini"},
        )
        res.raise_for_status()
        versions.append(res.json()["id"])

    return {"project_id": project_id, "agent_id": agent_id, "versions": versions}


async def create_evaluator(client: httpx.AsyncClient, project_id: str) -> str:
    res = await client.post(
        "/api/v1/evaluators",
        json={
            "project_id": project_id,
            "name": "Trajectory Match",
            "evaluator_type": "DETERMINISTIC",
        },
    )
    res.raise_for_status()
    evaluator_id = res.json()["id"]

    res = await client.post(
        f"/api/v1/evaluators/{evaluator_id}/versions",
        json={"version": 1, "code_ref": "trajectory_match", "config": {"mode": "PARTIAL"}},
    )
    res.raise_for_status()
    return res.json()["id"]


async def run_evaluation(
    client: httpx.AsyncClient, project_id, dataset_version_id, agent_version_id,
    evaluator_version_id, name,
) -> dict:
    res = await client.post(
        "/api/v1/evaluation-runs",
        json={
            "project_id": project_id,
            "dataset_version_id": dataset_version_id,
            "agent_version_id": agent_version_id,
            "name": name,
            "evaluators": [
                {
                    "evaluator_version_id": evaluator_version_id,
                    "code_ref": "trajectory_match",
                    "weight": 1.0,
                }
            ],
        },
    )
    res.raise_for_status()
    run = res.json()
    if run.get("status") in ("PENDING", "RUNNING"):
        assert res.status_code == 202
        run_id = run["id"]
        completed = await wait_for(
            lambda: client.get(f"/api/v1/evaluation-runs/{run_id}"),
            lambda r: r.status_code == 200 and r.json().get("status") in ("COMPLETED", "FAILED"),
            timeout=30.0,
        )
        assert completed is not None, f"evaluation run {run_id} never finished"
        return completed.json()
    return run


# ── 8. health readiness ─────────────────────────────────────────────────────

async def test_health_ready_reflects_real_dependencies(anonymous_client):
    res = await anonymous_client.get("/health/ready")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ready"
    for dependency in ("postgres", "clickhouse", "redis", "object_storage"):
        assert body["checks"][dependency] is True, f"{dependency} not actually reachable"


# ── 1 + 2. agent -> collector -> API -> Postgres + ClickHouse, and sessions ──

async def test_reference_agent_trace_reaches_postgres_and_clickhouse(engineer_client, pg):
    provisioned = await provision_project(engineer_client, "ingest")
    project_id = provisioned["project_id"]
    agent_version_id = provisioned["versions"][0]

    trace_id = emit_trace(project_id, agent_version_id, "booking_001", FULL_PLAN)

    trace_row = await wait_for(
        lambda: pg.fetchrow(
            "SELECT * FROM tracing.traces WHERE trace_id = $1;", trace_id
        ),
        lambda row: row is not None and row["span_count"] >= len(FULL_PLAN) + 3,
    )
    assert trace_row is not None, f"trace {trace_id} never reached Postgres"
    assert trace_row["status"] == "NORMALIZED"
    assert trace_row["span_count"] == len(FULL_PLAN) + 3  # root + 2 llm spans
    assert trace_row["is_complete"] is True
    assert str(trace_row["project_id"]) == project_id
    assert str(trace_row["agent_version_id"]) == agent_version_id

    assert clickhouse_span_count(trace_id) == trace_row["span_count"], (
        "ClickHouse span count disagrees with Postgres — spans were dropped "
        "(check the 90-day TTL and the collector exporter config)"
    )

    # Session reconstruction: exactly one session per trace, with a real hash.
    sessions = await pg.fetch(
        "SELECT * FROM tracing.sessions WHERE trace_id = $1;", trace_id
    )
    assert len(sessions) == 1, "collector batching must not fork a trace into several sessions"
    session = sessions[0]
    assert session["status"] == "READY"
    assert session["trajectory_hash"] and len(session["trajectory_hash"]) == 64
    assert str(trace_row["session_id"]) == str(session["id"])

    # The API rebuilds the observed tool sequence from the span store.
    res = await engineer_client.get(f"/api/v1/sessions/{session['id']}")
    assert res.status_code == 200
    detail = res.json()
    observed_tools = [
        e["tool_name"] for e in detail["trajectory"]["events"] if e["tool_name"]
    ]
    assert observed_tools == ["web_search", "retrieval", "calculator"]
    assert detail["trajectory"]["trajectory_hash"] == session["trajectory_hash"]


# ── 3. dataset version + JSONB round-trip ───────────────────────────────────

async def test_dataset_version_jsonb_round_trips_through_postgres(engineer_client, pg):
    provisioned = await provision_project(engineer_client, "jsonb")
    project_id = provisioned["project_id"]

    res = await engineer_client.post(
        "/api/v1/datasets", json={"project_id": project_id, "name": "JSONB Suite"}
    )
    res.raise_for_status()
    dataset_id = res.json()["id"]

    expected_trajectory = [{"tool": "book_flight", "args": {"class": "economy"}}]
    constraints = {"disallowed_tools": ["shell_exec"], "max_retries": 2}
    metadata = {"suite": "booking", "tags": ["regression", "smoke"]}

    res = await engineer_client.post(
        f"/api/v1/datasets/{dataset_id}/versions",
        json={
            "version": 1,
            "cases": [
                {
                    "case_key": "booking_001",
                    "input": BOOKING_INPUT,
                    "expected_output": "Booking confirmed",
                    "expected_trajectory": expected_trajectory,
                    "constraints": constraints,
                    "metadata": metadata,
                }
            ],
        },
    )
    res.raise_for_status()
    version_id = res.json()["id"]

    # Over the API: native JSON, not a JSON-encoded string.
    res = await engineer_client.get(f"/api/v1/dataset-versions/{version_id}/cases")
    case = res.json()["cases"][0]
    assert case["expected_trajectory"] == expected_trajectory
    assert isinstance(case["expected_trajectory"], list)
    assert case["constraints"] == constraints
    assert case["metadata"] == metadata

    # In Postgres: stored as real jsonb, not a quoted string.
    row = await pg.fetchrow(
        "SELECT expected_trajectory, constraints, jsonb_typeof(expected_trajectory) AS kind "
        "FROM datasets.dataset_cases WHERE dataset_version_id = $1;",
        uuid.UUID(version_id),
    )
    assert row["kind"] == "array", "expected_trajectory was double-encoded into a JSON string"
    assert row["expected_trajectory"] == expected_trajectory
    assert row["constraints"] == constraints


# ── 4 + 5. evaluation mismatch and evidence persistence ─────────────────────

async def test_evaluation_mismatch_produces_wrong_tool_evidence(engineer_client, pg):
    provisioned = await provision_project(engineer_client, "mismatch")
    project_id = provisioned["project_id"]
    agent_version_id = provisioned["versions"][0]

    trace_id = emit_trace(project_id, agent_version_id, "booking_001", FULL_PLAN)
    await wait_for(
        lambda: pg.fetchrow("SELECT 1 FROM tracing.sessions WHERE trace_id = $1;", trace_id),
        lambda row: row is not None,
    )

    res = await engineer_client.post(
        "/api/v1/datasets", json={"project_id": project_id, "name": "Mismatch Suite"}
    )
    dataset_id = res.json()["id"]
    res = await engineer_client.post(
        f"/api/v1/datasets/{dataset_id}/versions",
        json={
            "version": 1,
            "cases": [
                {
                    "case_key": "booking_001",
                    "input": BOOKING_INPUT,
                    "expected_output": "Booking confirmed",
                    # The agent will call web_search/retrieval/calculator instead.
                    "expected_trajectory": [{"tool": "book_flight"}],
                }
            ],
        },
    )
    dataset_version_id = res.json()["id"]
    evaluator_version_id = await create_evaluator(engineer_client, project_id)

    run = await run_evaluation(
        engineer_client, project_id, dataset_version_id, agent_version_id,
        evaluator_version_id, "Deliberate mismatch",
    )
    assert run["status"] == "COMPLETED"
    assert run["overall_score"] == 0.0

    results = await pg.fetch(
        "SELECT * FROM evaluation.evaluation_results WHERE evaluation_run_id = $1;",
        uuid.UUID(run["id"]),
    )
    assert len(results) == 1
    result = results[0]
    assert result["status"] == "FAILED"
    assert float(result["score"]) == 0.0
    # The evaluator saw the real reconstructed trajectory, not an empty stub.
    assert result["metadata"]["observed_steps"] == 3
    assert len(result["metadata"]["trajectory_hash"]) == 64
    assert result["session_id"] is not None

    evidence = await pg.fetch(
        "SELECT * FROM evaluation.evaluation_evidence WHERE evaluation_result_id = $1;",
        result["id"],
    )
    assert len(evidence) == 1
    item = evidence[0]
    assert item["evidence_type"] == "wrong_tool"
    assert item["expected_value"] == {"tool": "book_flight"}
    assert item["actual_value"] is not None, "actual_value must not be NULL for a real mismatch"
    assert item["actual_value"]["observed_tools"] == ["web_search", "retrieval", "calculator"]
    assert item["span_id"], "evidence must point at the span it came from"
    assert "book_flight" in item["message"]


# ── 6 + 7. regression detection and outbound webhook ────────────────────────

async def test_regression_is_detected_and_dispatched_to_a_webhook(
    engineer_client, pg, webhook_recorder
):
    provisioned = await provision_project(engineer_client, "regression")
    project_id = provisioned["project_id"]
    healthy_version, degraded_version = provisioned["versions"]

    # A healthy agent run and a degraded one, from the real agent.
    healthy_trace = emit_trace(project_id, healthy_version, "booking_001", FULL_PLAN)
    degraded_trace = emit_trace(project_id, degraded_version, "booking_001", DEGRADED_PLAN)
    for trace_id in (healthy_trace, degraded_trace):
        found = await wait_for(
            lambda tid=trace_id: pg.fetchrow(
                "SELECT 1 FROM tracing.sessions WHERE trace_id = $1;", tid
            ),
            lambda row: row is not None,
        )
        assert found is not None, f"trace {trace_id} never produced a session"

    # Dataset expecting the full booking trajectory.
    res = await engineer_client.post(
        "/api/v1/datasets", json={"project_id": project_id, "name": "Regression Suite"}
    )
    dataset_id = res.json()["id"]
    res = await engineer_client.post(
        f"/api/v1/datasets/{dataset_id}/versions",
        json={
            "version": 1,
            "cases": [
                {
                    "case_key": "booking_001",
                    "input": BOOKING_INPUT,
                    "expected_trajectory": [
                        {"tool": "web_search"}, {"tool": "retrieval"}, {"tool": "calculator"}
                    ],
                }
            ],
        },
    )
    dataset_version_id = res.json()["id"]
    evaluator_version_id = await create_evaluator(engineer_client, project_id)

    # Register the outbound alert target before anything regresses.
    res = await engineer_client.post(
        "/api/v1/webhooks",
        json={
            "project_id": project_id,
            "kind": "GENERIC",
            "target_url": webhook_recorder.url,
            "min_severity": "MEDIUM",
        },
    )
    res.raise_for_status()
    webhook_id = res.json()["id"]

    # Three healthy baselines give SPC a stable control window.
    for index in range(3):
        baseline = await run_evaluation(
            engineer_client, project_id, dataset_version_id, healthy_version,
            evaluator_version_id, f"Baseline {index + 1}",
        )
        assert baseline["overall_score"] == 1.0
        assert baseline["is_regression"] is False

    candidate = await run_evaluation(
        engineer_client, project_id, dataset_version_id, degraded_version,
        evaluator_version_id, "Degraded candidate",
    )
    assert candidate["overall_score"] < 0.5
    assert candidate["is_regression"] is True, "run was not flagged as a regression"

    events = await pg.fetch(
        "SELECT * FROM regression.regression_events WHERE evaluation_run_id = $1;",
        uuid.UUID(candidate["id"]),
    )
    assert len(events) == 1, "no regression_events row was written"
    event = events[0]
    assert event["severity"] == "CRITICAL"
    assert float(event["baseline_score"]) == 1.0
    assert float(event["current_score"]) == pytest.approx(candidate["overall_score"])
    assert float(event["score_delta"]) < -0.5
    # The candidate must not be its own baseline.
    assert str(event["baseline_run_id"]) != candidate["id"]
    assert event["metric_name"] == "composite_score"
    assert event["detection_method"]
    assert event["message"]
    assert event["root_cause_analysis"]["primary_cause"]

    # A real HTTP POST must have arrived at the listener.
    delivered = webhook_recorder.wait_for(
        lambda entry: entry["payload"].get("regression_id") == str(event["id"])
    )
    assert delivered is not None, (
        "no outbound HTTP POST was received for the regression event"
    )
    assert delivered["headers"].get("Content-Type") == "application/json"
    payload = delivered["payload"]
    assert payload["event_type"] == "regression_detected"
    assert payload["severity"] == "CRITICAL"
    assert payload["evaluation_run_id"] == candidate["id"]
    assert payload["baseline_score"] == 1.0

    dispatches = await pg.fetch(
        "SELECT * FROM regression.alert_dispatches WHERE regression_event_id = $1;",
        event["id"],
    )
    assert len(dispatches) == 1
    assert dispatches[0]["status"] == "SENT"
    assert dispatches[0]["response_code"] == 200
    assert str(dispatches[0]["alert_webhook_id"]) == webhook_id

    # The report artifacts must be in object storage, not inlined in Postgres.
    reports = await pg.fetch(
        "SELECT * FROM regression.evaluation_reports WHERE evaluation_run_id = $1 ORDER BY format;",
        uuid.UUID(candidate["id"]),
    )
    assert {r["format"] for r in reports} == {"csv", "json", "md"}
    for report in reports:
        assert report["report_type"] == "regression_summary"
        assert report["storage_key"].startswith(f"reports/run_{candidate['id']}/")
        assert report["report_markdown"] is None

    res = await engineer_client.get(f"/api/v1/reports/{candidate['id']}")
    assert res.status_code == 200
    fetched = res.json()
    assert fetched["summary"]["is_regression"] is True
    assert "# Traject Evaluation Report" in fetched["report_markdown"]


# ── RBAC enforcement against the live API ───────────────────────────────────

async def test_rbac_is_enforced_by_the_running_api(
    anonymous_client, viewer_client, engineer_client
):
    provisioned = await provision_project(engineer_client, "rbac")
    project_id = provisioned["project_id"]

    res = await engineer_client.post(
        "/api/v1/datasets", json={"project_id": project_id, "name": "RBAC Suite"}
    )
    dataset_id = res.json()["id"]
    version_payload = {
        "version": 1,
        "cases": [{"case_key": "rbac_probe", "input": "probe"}],
    }

    # No credentials.
    res = await anonymous_client.get("/api/v1/datasets")
    assert res.status_code == 401
    res = await anonymous_client.post(
        f"/api/v1/datasets/{dataset_id}/versions", json=version_payload
    )
    assert res.status_code == 401

    # Invalid credentials.
    res = await anonymous_client.get(
        "/api/v1/datasets", headers={"Authorization": "Bearer definitely-not-a-key"}
    )
    assert res.status_code == 401

    # VIEWER may read but not write.
    res = await viewer_client.get("/api/v1/datasets")
    assert res.status_code == 200
    res = await viewer_client.post(
        f"/api/v1/datasets/{dataset_id}/versions", json=version_payload
    )
    assert res.status_code == 403
    assert "VIEWER" in res.json()["detail"]

    res = await viewer_client.post(
        "/api/v1/webhooks",
        json={
            "project_id": project_id,
            "kind": "GENERIC",
            "target_url": "http://example.invalid/never-used",
        },
    )
    assert res.status_code == 403

    # ENGINEER may write.
    res = await engineer_client.post(
        f"/api/v1/datasets/{dataset_id}/versions", json=version_payload
    )
    assert res.status_code == 200

    # OpenAPI advertises the scheme.
    res = await engineer_client.get("/openapi.json")
    schema = res.json()
    assert "TrajectApiKey" in schema["components"]["securitySchemes"]
    assert schema["paths"]["/api/v1/datasets"]["get"]["security"]


# ── SYSTEM_DESIGN §16: platform metrics ─────────────────────────────────────

async def test_metrics_endpoint_publishes_the_named_platform_metrics(
    anonymous_client, engineer_client, pg
):
    """The metrics §16 names must exist and move when the platform does work."""
    provisioned = await provision_project(engineer_client, "metrics")
    project_id = provisioned["project_id"]
    agent_version_id = provisioned["versions"][0]

    trace_id = emit_trace(project_id, agent_version_id, "booking_001", FULL_PLAN)
    await wait_for(
        lambda: pg.fetchrow("SELECT 1 FROM tracing.sessions WHERE trace_id = $1;", trace_id),
        lambda row: row is not None,
    )

    res = await anonymous_client.get("/metrics")
    assert res.status_code == 200
    assert "text/plain" in res.headers["content-type"]
    body = res.text

    for metric in [
        "traject_traces_ingested_total",
        "traject_spans_ingested_total",
        "traject_ingestion_errors_total",
        "traject_queue_lag",
        "traject_evaluation_duration_seconds",
        "traject_evaluator_runs_total",
        "traject_judge_latency_seconds",
        "traject_regressions_detected_total",
        "traject_alerts_dispatched_total",
    ]:
        assert metric in body, f"{metric} is not published"

    # The counter for this project must reflect the trace just ingested.
    marker = f'traject_traces_ingested_total{{project_id="{project_id}"}}'
    line = next((ln for ln in body.splitlines() if ln.startswith(marker)), None)
    assert line is not None, f"no ingestion counter for project {project_id}"
    assert float(line.split()[-1]) >= 1.0


async def test_regression_event_carries_the_statistical_comparison(
    engineer_client, pg, webhook_recorder
):
    """SYSTEM_DESIGN §12 / FR-09: bootstrap CIs, p-value and pass-rate delta."""
    provisioned = await provision_project(engineer_client, "stats")
    project_id = provisioned["project_id"]
    healthy_version, degraded_version = provisioned["versions"]

    case_keys = [f"case_{i}" for i in range(1, 6)]
    for case_key in case_keys:
        emit_trace(project_id, healthy_version, case_key, FULL_PLAN)
        emit_trace(project_id, degraded_version, case_key, DEGRADED_PLAN)

    found = await wait_for(
        lambda: pg.fetchval(
            "SELECT count(*) FROM tracing.sessions WHERE project_id = $1;",
            uuid.UUID(project_id),
        ),
        lambda count: (count or 0) >= 2 * len(case_keys),
    )
    assert found and found >= 2 * len(case_keys), "not every case produced a session"

    res = await engineer_client.post(
        "/api/v1/datasets", json={"project_id": project_id, "name": "Stats Suite"}
    )
    dataset_id = res.json()["id"]
    res = await engineer_client.post(
        f"/api/v1/datasets/{dataset_id}/versions",
        json={
            "version": 1,
            "cases": [
                {
                    "case_key": case_key,
                    "input": BOOKING_INPUT,
                    "expected_trajectory": [
                        {"tool": "web_search"}, {"tool": "retrieval"}, {"tool": "calculator"}
                    ],
                }
                for case_key in case_keys
            ],
        },
    )
    dataset_version_id = res.json()["id"]
    evaluator_version_id = await create_evaluator(engineer_client, project_id)

    for index in range(3):
        baseline = await run_evaluation(
            engineer_client, project_id, dataset_version_id, healthy_version,
            evaluator_version_id, f"Stats baseline {index + 1}",
        )
        assert baseline["overall_score"] == 1.0

    candidate = await run_evaluation(
        engineer_client, project_id, dataset_version_id, degraded_version,
        evaluator_version_id, "Stats candidate",
    )
    assert candidate["is_regression"] is True

    event = await pg.fetchrow(
        "SELECT * FROM regression.regression_events WHERE evaluation_run_id = $1;",
        uuid.UUID(candidate["id"]),
    )
    assert event is not None
    assert event["p_value"] is not None, "Welch t-test result was not persisted"
    assert event["confidence_lower"] is not None
    assert event["confidence_upper"] is not None
    assert float(event["confidence_upper"]) < 0, (
        "the bootstrap interval for a real drop should exclude zero"
    )
    assert "welch_t_test" in event["detection_method"]

    report = (await engineer_client.get(f"/api/v1/reports/{candidate['id']}")).json()
    stats = report["summary"]["statistics"]
    assert stats["method"] == "bootstrap+welch_t"
    assert stats["baseline"]["count"] == 3 * len(case_keys)
    assert stats["candidate"]["count"] == len(case_keys)
    assert stats["baseline"]["pass_rate"] == 1.0
    assert stats["candidate"]["pass_rate"] == 0.0
    assert stats["pass_rate_delta"] == -1.0
    assert stats["is_statistically_significant"] is True
    assert stats["is_practically_significant"] is True
    assert stats["mean_delta_ci"]["resamples"] == 2000


async def test_cross_workspace_denial_on_live_stack(engineer_client, pg):
    import hashlib
    import os

    provisioned = await provision_project(engineer_client, "iso-a")
    project_a = provisioned["project_id"]
    agent_ver_a = provisioned["versions"][0]

    # Create workspace B, user B, membership, and an API key scoped strictly to workspace B
    ws_b = uuid.uuid4()
    user_b = uuid.uuid4()
    key_b = f"traject_ws_b_{uuid.uuid4().hex[:12]}"
    key_hash = hashlib.sha256(key_b.encode("utf-8")).hexdigest()
    await pg.execute(
        "INSERT INTO core.workspaces (id, name, slug) VALUES ($1, $2, $3);",
        ws_b, f"Workspace B {ws_b.hex[:6]}", f"ws-b-{ws_b.hex[:6]}",
    )
    await pg.execute(
        "INSERT INTO identity.users (id, email, name) VALUES ($1, $2, $3);",
        user_b, f"userb_{ws_b.hex[:6]}@traject.local", "Workspace B User",
    )
    await pg.execute(
        "INSERT INTO identity.workspace_members (workspace_id, user_id, role) VALUES ($1, $2, 'ENGINEER');",
        ws_b, user_b,
    )
    await pg.execute(
        "INSERT INTO identity.api_keys (id, user_id, name, key_prefix, key_hash) "
        "VALUES ($1, $2, $3, $4, $5);",
        uuid.uuid4(), user_b, "ws-b-key", key_b[:12], key_hash,
    )

    api_url = os.environ.get("TRAJECT_API_URL", "http://api:8000")
    async with httpx.AsyncClient(
        base_url=api_url,
        headers={"Authorization": f"Bearer {key_b}"},
        timeout=15.0,
    ) as client_b:
        # Reading workspace A's project must fail with 403
        r_proj = await client_b.get(f"/api/v1/projects/{project_a}/agents")
        assert r_proj.status_code == 403

        # Unfiltered project list for workspace B must not contain project A
        r_list = await client_b.get("/api/v1/projects")
        assert r_list.status_code == 200
        assert all(p["id"] != project_a for p in r_list.json().get("projects", []))

        # OTLP ingestion targeting workspace A's project must fail with 403
        r_otlp = await client_b.post("/api/v1/traces/otlp", json={
            "spans": [{
                "trace_id": uuid.uuid4().hex,
                "span_id": uuid.uuid4().hex[:16],
                "name": "probe",
                "attributes": {
                    "traject.project_id": project_a,
                    "traject.agent_version_id": agent_ver_a,
                },
            }]
        })
        assert r_otlp.status_code == 403


async def test_submillisecond_sibling_spans_reconstruct_in_execution_order(engineer_client, pg):
    """Sibling tool spans <1ms apart with reverse-ordered span IDs must reconstruct in execution order."""
    from traject_schemas.events import EventType
    from traject_trajectory.reconstruction import reconstruct_trajectory

    provisioned = await provision_project(engineer_client, "subms-order")
    project_id = provisioned["project_id"]
    agent_version_id = provisioned["versions"][0]

    import time

    trace_id = uuid.uuid4().hex
    session_id = str(uuid.uuid4())
    base_ns = int(time.time()) * 1_000_000_000  # exact millisecond boundary (current time)

    def _attr(k: str, v: str) -> dict:
        return {"key": k, "value": {"stringValue": v}}

    otlp_payload = {
        "resourceSpans": [{
            "resource": {"attributes": [_attr("service.name", "subms-test")]},
            "scopeSpans": [{
                "spans": [
                    {
                        "traceId": trace_id,
                        "spanId": "0000000000000001",
                        "name": "agent.run",
                        "kind": 1,
                        "startTimeUnixNano": str(base_ns),
                        "endTimeUnixNano": str(base_ns + 900_000),
                        "attributes": [
                            _attr("traject.project_id", project_id),
                            _attr("traject.agent_version_id", agent_version_id),
                            _attr("traject.session_id", session_id),
                            _attr("traject.event_type", "METADATA"),
                        ],
                    },
                    {
                        "traceId": trace_id,
                        "spanId": "fffffffffffffff3",
                        "parentSpanId": "0000000000000001",
                        "name": "tool.web_search",
                        "kind": 3,
                        "startTimeUnixNano": str(base_ns + 100_000),
                        "endTimeUnixNano": str(base_ns + 150_000),
                        "attributes": [
                            _attr("traject.project_id", project_id),
                            _attr("traject.agent_version_id", agent_version_id),
                            _attr("traject.session_id", session_id),
                            _attr("traject.event_type", "TOOL_CALL"),
                            _attr("tool.name", "web_search"),
                        ],
                    },
                    {
                        "traceId": trace_id,
                        "spanId": "fffffffffffffff2",
                        "parentSpanId": "0000000000000001",
                        "name": "tool.retrieval",
                        "kind": 3,
                        "startTimeUnixNano": str(base_ns + 200_000),
                        "endTimeUnixNano": str(base_ns + 250_000),
                        "attributes": [
                            _attr("traject.project_id", project_id),
                            _attr("traject.agent_version_id", agent_version_id),
                            _attr("traject.session_id", session_id),
                            _attr("traject.event_type", "TOOL_CALL"),
                            _attr("tool.name", "retrieval"),
                        ],
                    },
                    {
                        "traceId": trace_id,
                        "spanId": "fffffffffffffff1",
                        "parentSpanId": "0000000000000001",
                        "name": "tool.calculator",
                        "kind": 3,
                        "startTimeUnixNano": str(base_ns + 300_000),
                        "endTimeUnixNano": str(base_ns + 350_000),
                        "attributes": [
                            _attr("traject.project_id", project_id),
                            _attr("traject.agent_version_id", agent_version_id),
                            _attr("traject.session_id", session_id),
                            _attr("traject.event_type", "TOOL_CALL"),
                            _attr("tool.name", "calculator"),
                        ],
                    },
                ],
            }],
        }],
    }

    r_post = await engineer_client.post("/api/v1/traces/otlp", json=otlp_payload)
    assert r_post.status_code in (200, 202), r_post.text

    trace_row = await wait_for(
        lambda: pg.fetchrow("SELECT * FROM tracing.traces WHERE trace_id = $1;", trace_id),
        lambda row: row is not None and row["span_count"] >= 4,
    )
    assert trace_row is not None

    r_get = await engineer_client.get(f"/api/v1/traces/{trace_id}")
    assert r_get.status_code == 200
    traj = reconstruct_trajectory(r_get.json()["spans"])
    observed_tools = [e.tool_name for e in traj.events if e.event_type == EventType.TOOL_CALL]
    assert observed_tools == ["web_search", "retrieval", "calculator"]


async def test_legacy_zero_ns_and_mixed_spans_fallback(engineer_client, pg):
    """Rows with start_time_ns=0 (including mixed old+new traces) must fall back to stored timestamps safely."""
    import json
    from datetime import datetime, timezone

    from traject_schemas.events import EventType
    from traject_trajectory.reconstruction import reconstruct_trajectory

    provisioned = await provision_project(engineer_client, "legacy-ns")
    project_id = provisioned["project_id"]
    agent_version_id = provisioned["versions"][0]

    trace_id = uuid.uuid4().hex
    now_sec = int(time.time())
    base_ns = now_sec * 1_000_000_000

    def _ts_str(offset_ms: int) -> str:
        dt = datetime.fromtimestamp(now_sec + offset_ms / 1000.0, tz=timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M:%S.") + f"{dt.microsecond // 1000:03d}"

    rows = [
        {
            "timestamp": _ts_str(0),
            "trace_id": trace_id,
            "span_id": "0000000000000001",
            "parent_span_id": "",
            "project_id": project_id,
            "agent_version_id": agent_version_id,
            "span_name": "agent.run",
            "span_kind": "INTERNAL",
            "event_type": "METADATA",
            "start_time": _ts_str(0),
            "end_time": _ts_str(900),
            "start_time_ns": 0,
            "end_time_ns": 0,
            "duration_ms": 900,
            "tool_name": "",
            "status": "OK",
        },
        {
            "timestamp": _ts_str(200),
            "trace_id": trace_id,
            "span_id": "fffffffffffffff3",
            "parent_span_id": "0000000000000001",
            "project_id": project_id,
            "agent_version_id": agent_version_id,
            "span_name": "tool.web_search",
            "span_kind": "CLIENT",
            "event_type": "TOOL_CALL",
            "start_time": _ts_str(200),
            "end_time": _ts_str(250),
            "start_time_ns": base_ns + 200_000_000,
            "end_time_ns": base_ns + 250_000_000,
            "duration_ms": 50,
            "tool_name": "web_search",
            "status": "OK",
        },
        {
            "timestamp": _ts_str(500),
            "trace_id": trace_id,
            "span_id": "0000000000000002",
            "parent_span_id": "0000000000000001",
            "project_id": project_id,
            "agent_version_id": agent_version_id,
            "span_name": "tool.calculator",
            "span_kind": "CLIENT",
            "event_type": "TOOL_CALL",
            "start_time": _ts_str(500),
            "end_time": _ts_str(550),
            "start_time_ns": 0,
            "end_time_ns": 0,
            "duration_ms": 50,
            "tool_name": "calculator",
            "status": "OK",
        },
    ]

    payload = "\n".join(json.dumps(r) for r in rows)
    async with httpx.AsyncClient(timeout=10.0) as ch:
        ins = await ch.post(
            f"{CLICKHOUSE_URL}/?database=traject&query=INSERT%20INTO%20traject.spans%20FORMAT%20JSONEachRow",
            content=payload,
        )
        assert ins.status_code == 200, ins.text

    await pg.execute(
        """
        INSERT INTO tracing.traces (id, trace_id, project_id, agent_version_id, start_time, end_time, status, span_count, is_complete)
        VALUES ($1, $2, $3, $4, NOW(), NOW(), 'NORMALIZED', 3, true);
        """,
        uuid.uuid4(), trace_id, uuid.UUID(project_id), uuid.UUID(agent_version_id),
    )

    r_get = await engineer_client.get(f"/api/v1/traces/{trace_id}")
    assert r_get.status_code == 200
    spans = r_get.json()["spans"]
    assert [s["span_name"] for s in spans] == ["agent.run", "tool.web_search", "tool.calculator"]

    traj = reconstruct_trajectory(spans)
    assert [e.tool_name for e in traj.events if e.event_type == EventType.TOOL_CALL] == ["web_search", "calculator"]

    # Also verify an existing legacy (start_time_ns=0) trace on the upgraded volume if present
    async with httpx.AsyncClient(timeout=10.0) as ch:
        q = await ch.get(
            f"{CLICKHOUSE_URL}/",
            params={"database": "traject", "query": "SELECT trace_id FROM traject.spans WHERE start_time_ns = 0 LIMIT 1"},
        )
        legacy_tid = q.text.strip()
        if legacy_tid:
            q_spans = await ch.get(
                f"{CLICKHOUSE_URL}/",
                params={
                    "database": "traject",
                    "query": f"SELECT * FROM traject.spans WHERE trace_id = '{legacy_tid}' FORMAT JSONEachRow",
                },
            )
            legacy_rows = [json.loads(line) for line in q_spans.text.strip().splitlines() if line.strip()]
            legacy_traj = reconstruct_trajectory(legacy_rows)
            assert len(legacy_traj.events) == len(legacy_rows)
            assert legacy_traj.is_complete is True

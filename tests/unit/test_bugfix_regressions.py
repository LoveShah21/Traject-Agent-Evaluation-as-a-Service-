"""Regression tests for the defects found in the 2026-09-03 platform audit.

Each test here pins one specific bug so it cannot come back silently. These are
pure/in-process tests; the live end-to-end proof lives in tests/integration/.
"""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
import yaml
from api.services.regression_service import derive_detection_method, map_spc_severity
from traject_regression.spc import evaluate_spc_rules
from traject_schemas.events import CanonicalEvent, EventType
from traject_schemas.evidence import EvidenceType
from traject_schemas.serialization import json_dumps, json_loads
from traject_trajectory.matcher import MatchMode, TrajectoryMatcher
from traject_trajectory.reconstruction import SessionTrajectory


def _event(tool: str, idx: int) -> CanonicalEvent:
    return CanonicalEvent(
        event_id=f"span{idx}",
        trace_id="trace-1",
        span_id=f"span{idx}",
        parent_span_id="root",
        timestamp=datetime(2026, 9, 3, 12, 0, idx, tzinfo=timezone.utc),
        event_type=EventType.TOOL_CALL,
        name=f"tool.{tool}",
        tool_name=tool,
        arguments={},
    )


def _trajectory(tools) -> SessionTrajectory:
    events = [_event(t, i) for i, t in enumerate(tools)]
    return SessionTrajectory(
        trace_id="trace-1",
        is_complete=True,
        events=events,
        trajectory_hash="hash-1",
        total_spans=len(events),
    )


# ── Bug 1: OTel collector exporter config ────────────────────────────────────

def test_collector_exporter_is_configured_for_the_json_ingestion_route():
    """The API parses OTLP/JSON at an exact path; endpoint/proto/gzip all 404 or 400."""
    with open("infra/otel/otel-collector-config.yaml", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    exporter = config["exporters"]["otlphttp/traject"]
    # `endpoint` would make the exporter append "/v1/traces" and 404.
    assert "endpoint" not in exporter
    assert exporter["traces_endpoint"].endswith("/api/v1/traces/otlp")
    # Default protobuf encoding and gzip compression both produce HTTP 400.
    assert exporter["encoding"] == "json"
    assert exporter["compression"] == "none"


# ── Bug 2: asyncpg JSONB codec ───────────────────────────────────────────────

def test_jsonb_codec_round_trips_native_objects():
    expected_trajectory = [{"tool": "book_flight"}]
    assert json_loads(json_dumps(expected_trajectory)) == expected_trajectory


def test_jsonb_codec_is_tolerant_of_already_decoded_values():
    assert json_loads({"a": 1}) == {"a": 1}
    assert json_loads(None) is None


def test_jsonb_encoder_handles_uuid_datetime_and_decimal():
    """Report persistence failed with 'Object of type UUID is not JSON serializable'."""
    payload = {
        "run_id": UUID("11111111-2222-3333-4444-555555555555"),
        "generated_at": datetime(2026, 9, 3, 12, 0, tzinfo=timezone.utc),
        "score": Decimal("0.1333"),
        "status": EvidenceType.WRONG_TOOL,
    }
    decoded = json_loads(json_dumps(payload))
    assert decoded["run_id"] == "11111111-2222-3333-4444-555555555555"
    assert decoded["generated_at"].startswith("2026-09-03T12:00:00")
    assert decoded["score"] == pytest.approx(0.1333)
    assert decoded["status"] == "wrong_tool"


# ── Bug 3: evaluation must see the real trajectory / classify it correctly ───

def test_partial_match_reports_wrong_tool_with_populated_actual_value():
    """Expected book_flight, agent did web_search/retrieval/calculator."""
    matcher = TrajectoryMatcher(mode=MatchMode.PARTIAL)
    result = matcher.match(
        trajectory=_trajectory(["web_search", "retrieval", "calculator"]),
        expected_trajectory=[{"tool": "book_flight"}],
    )

    assert result.observed_steps == 3
    assert result.status.value == "FAILED"
    assert len(result.evidence) == 1
    evidence = result.evidence[0]
    assert evidence.evidence_type == EvidenceType.WRONG_TOOL
    assert evidence.expected_value == {"tool": "book_flight"}
    assert evidence.actual_value is not None
    assert evidence.actual_value["tool"] == "web_search"
    assert evidence.actual_value["observed_tools"] == ["web_search", "retrieval", "calculator"]
    assert evidence.span_id == "span0"


def test_partial_match_reports_missing_event_only_when_nothing_was_observed():
    matcher = TrajectoryMatcher(mode=MatchMode.PARTIAL)
    result = matcher.match(
        trajectory=_trajectory([]),
        expected_trajectory=[{"tool": "book_flight"}],
    )
    assert result.observed_steps == 0
    assert result.evidence[0].evidence_type == EvidenceType.MISSING_EVENT
    assert result.evidence[0].actual_value == {"observed_tools": []}
    assert result.status.value == "FAILED"


def test_semantic_match_also_classifies_wrong_tool():
    matcher = TrajectoryMatcher(mode=MatchMode.SEMANTIC)
    result = matcher.match(
        trajectory=_trajectory(["calculator"]),
        expected_trajectory=[{"tool": "book_flight"}],
    )
    assert result.evidence[0].evidence_type == EvidenceType.WRONG_TOOL
    assert result.evidence[0].actual_value["observed_tools"] == ["calculator"]


def test_matching_trajectory_still_passes():
    matcher = TrajectoryMatcher(mode=MatchMode.PARTIAL)
    result = matcher.match(
        trajectory=_trajectory(["web_search", "retrieval", "calculator"]),
        expected_trajectory=[{"tool": "web_search"}, {"tool": "retrieval"}, {"tool": "calculator"}],
    )
    assert result.score == 1.0
    assert result.status.value == "PASSED"
    assert result.evidence == []


# ── Bug 4: regression self-comparison ────────────────────────────────────────

def test_run_id_comparison_is_type_safe():
    """asyncpg returns uuid.UUID; the in-memory store returns str."""
    run_id = uuid4()
    all_runs = [
        {"id": run_id, "status": "COMPLETED", "overall_score": Decimal("0.1333")},
        {"id": uuid4(), "status": "COMPLETED", "overall_score": Decimal("1.0")},
    ]
    past = [r for r in all_runs if str(r.get("id")) != str(run_id)]
    assert len(past) == 1
    assert past[0]["id"] != run_id


def test_spc_flags_a_full_score_collapse_against_a_stable_baseline():
    spc = evaluate_spc_rules(current_score=0.1333, history_scores=[1.0, 1.0, 1.0])
    assert spc.is_out_of_control is True
    assert spc.severity == "CRITICAL"
    assert derive_detection_method(spc, -0.8667) == "shewhart_3sigma"


def test_spc_severity_maps_onto_the_regression_severity_domain():
    """`regression.severity` is LOW/MEDIUM/HIGH/CRITICAL; SPC emits WARNING/INFO."""
    assert map_spc_severity("CRITICAL") == "CRITICAL"
    assert map_spc_severity("WARNING") == "MEDIUM"
    assert map_spc_severity("INFO") == "LOW"
    assert map_spc_severity("something-else") == "LOW"


# ── Bug 5: batched collector exports must not fork a trace's session ─────────

def test_session_id_is_resolved_from_any_span_carrying_the_tag():
    from api.services.trace_service import trace_service

    session_uuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    spans = [
        {"span_id": "child", "attributes": {"traject.project_id": "x"}},
        {"span_id": "root", "attributes": {"traject.session_id": session_uuid}},
    ]
    assert trace_service._span_tag(spans[1], "traject.session_id") == session_uuid
    resolved = trace_service._resolve_tag_uuid(
        spans, "traject.session_id", UUID(int=0)
    )
    assert resolved == UUID(session_uuid)


def test_span_deduplication_collapses_redelivered_spans():
    from api.services.trace_service import trace_service

    spans = [{"span_id": "a"}, {"span_id": "b"}, {"span_id": "a"}]
    assert [s["span_id"] for s in trace_service._dedupe_spans(spans)] == ["a", "b"]


# ── Bug 6: report persistence — object storage pointers, not bodies ─────────

def test_report_storage_key_follows_the_database_design_layout():
    from api.services.storage_service import storage_service

    key = storage_service.report_key("11111111-2222-3333-4444-555555555555", "json")
    assert key == "reports/run_11111111-2222-3333-4444-555555555555/report.json"


def test_compose_defines_an_object_store_and_wires_it_into_the_api():
    with open("docker-compose.yml", encoding="utf-8") as f:
        compose = yaml.safe_load(f)

    assert "minio" in compose["services"], "DATABASE_DESIGN §5 requires object storage"
    api_env = compose["services"]["api"]["environment"]
    assert api_env["OBJECT_STORAGE_ENDPOINT"].startswith("http://minio:")
    assert api_env["OBJECT_STORAGE_BUCKET"]


def test_evidence_type_includes_low_confidence():
    from traject_schemas.evidence import EvidenceType

    assert EvidenceType.LOW_CONFIDENCE.value == "low_confidence"


@pytest.mark.asyncio
async def test_project_service_get_agent_version():
    from api.services.project_service import project_service

    ver = await project_service.get_agent_version(project_service.DEFAULT_AGENT_VERSION_ID)
    assert ver is not None
    assert ver["version"] == "v1.0.0"


@pytest.mark.asyncio
async def test_get_evaluators_returns_builtin_evaluators():
    from api.main import app
    from api.services.project_service import project_service
    from httpx import ASGITransport, AsyncClient

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get(f"/api/v1/evaluators?project_id={project_service.DEFAULT_PROJECT_ID}")
        assert res.status_code == 200
        data = res.json()
        assert data["count"] >= 5
        names = {e["name"] for e in data["evaluators"]}
        assert "Trajectory Matcher" in names
        assert "LLM Judge" in names
        assert all(len(e.get("versions", [])) >= 1 for e in data["evaluators"])


@pytest.mark.asyncio
async def test_ingest_mode_queued_enqueues_without_inline_processing(monkeypatch):
    from unittest.mock import AsyncMock

    from api.config import settings
    from api.core.database import db_manager
    from api.services.trace_service import trace_service

    fake_redis = AsyncMock()
    monkeypatch.setattr(settings, "INGEST_MODE", "queued")
    monkeypatch.setattr(db_manager, "redis_client", fake_redis)
    inline_spy = AsyncMock()
    monkeypatch.setattr(trace_service, "process_and_store_spans", inline_spy)

    payload = {
        "spans": [
            {
                "trace_id": "t_queued_1",
                "span_id": "s_queued_1",
                "name": "agent.session",
                "timestamp": "2026-08-29T12:00:00Z",
            }
        ]
    }
    res = await trace_service.ingest_otlp_payload(payload)
    assert res["status"] == "QUEUED"
    fake_redis.xadd.assert_awaited_once()
    inline_spy.assert_not_awaited()


@pytest.mark.asyncio
async def test_db_configured_fails_loudly_instead_of_in_memory_fallback(monkeypatch):
    from api.core.database import db_manager
    from api.services.project_service import project_service

    class BrokenPool:
        def acquire(self):
            raise RuntimeError("database connection lost")

    monkeypatch.setattr(db_manager, "pg_pool", BrokenPool())
    with pytest.raises(RuntimeError, match="database connection lost"):
        await project_service.get_projects()

"""Schema conformance against DATABASE_DESIGN.md, checked on the live database.

Pins the deviations migration 008 closed so they cannot silently reappear.
Deviations that are intentional are documented in docs/DECISIONS.md (Decision
007) and are deliberately not asserted here.
"""
import httpx
import pytest

from _settings import CLICKHOUSE_URL

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

EXPECTED_SCHEMAS = {"identity", "core", "datasets", "evaluation", "regression", "tracing"}


async def _columns(pg, schema, table):
    rows = await pg.fetch(
        """
        SELECT column_name, data_type, udt_name, is_nullable,
               numeric_precision, numeric_scale
        FROM information_schema.columns
        WHERE table_schema = $1 AND table_name = $2;
        """,
        schema, table,
    )
    return {r["column_name"]: dict(r) for r in rows}


async def test_all_six_domain_schemas_exist(pg):
    rows = await pg.fetch(
        "SELECT nspname FROM pg_namespace WHERE nspname = ANY($1::text[]);",
        list(EXPECTED_SCHEMAS),
    )
    assert {r["nspname"] for r in rows} == EXPECTED_SCHEMAS


async def test_enum_domains_from_database_design_exist(pg):
    expected = {
        ("identity", "workspace_role"): {"OWNER", "ADMIN", "ENGINEER", "VIEWER"},
        ("evaluation", "evaluator_type"): {"DETERMINISTIC", "LLM_JUDGE", "COMPOSITE"},
        ("evaluation", "run_status"): {"PENDING", "RUNNING", "COMPLETED", "FAILED"},
        ("evaluation", "run_type"): {"BASELINE", "CANDIDATE", "PRODUCTION", "BENCHMARK"},
        ("evaluation", "result_status"): {"PASSED", "FAILED", "ERROR", "SKIPPED"},
        ("regression", "severity"): {"LOW", "MEDIUM", "HIGH", "CRITICAL"},
        ("regression", "webhook_kind"): {"SLACK", "GENERIC", "EMAIL"},
        ("tracing", "session_status"): {"PENDING", "READY", "ERROR"},
    }
    for (schema, name), labels in expected.items():
        rows = await pg.fetch(
            """
            SELECT e.enumlabel FROM pg_type t
            JOIN pg_namespace n ON n.oid = t.typnamespace
            JOIN pg_enum e ON e.enumtypid = t.oid
            WHERE n.nspname = $1 AND t.typname = $2;
            """,
            schema, name,
        )
        assert rows, f"{schema}.{name} does not exist"
        assert {r["enumlabel"] for r in rows} == labels, f"{schema}.{name} labels differ"


async def test_enum_backed_columns_actually_use_their_domain(pg):
    for schema, table, column, udt in [
        ("evaluation", "evaluators", "evaluator_type", "evaluator_type"),
        ("evaluation", "evaluation_runs", "status", "run_status"),
        ("evaluation", "evaluation_runs", "run_type", "run_type"),
        ("evaluation", "evaluation_results", "status", "result_status"),
        ("regression", "regression_events", "severity", "severity"),
        ("identity", "workspace_members", "role", "workspace_role"),
        ("tracing", "sessions", "status", "session_status"),
    ]:
        cols = await _columns(pg, schema, table)
        assert cols[column]["udt_name"] == udt, (
            f"{schema}.{table}.{column} is {cols[column]['data_type']}, not the {udt} domain"
        )


async def test_run_evaluator_junction_supports_required_evaluators(pg):
    cols = await _columns(pg, "evaluation", "evaluation_run_evaluators")
    assert "is_required" in cols, "DATABASE_DESIGN section 4 requires is_required"
    assert cols["is_required"]["is_nullable"] == "NO"
    assert "created_at" in cols


async def test_nullability_matches_the_design(pg):
    runs = await _columns(pg, "evaluation", "evaluation_runs")
    # NULL for pure production-monitoring runs.
    assert runs["dataset_version_id"]["is_nullable"] == "YES"
    assert runs["run_type"]["is_nullable"] == "NO"

    results = await _columns(pg, "evaluation", "evaluation_results")
    # NULL when the evaluator errored or was skipped.
    assert results["score"]["is_nullable"] == "YES"
    assert results["duration_ms"]["is_nullable"] == "YES"

    versions = await _columns(pg, "evaluation", "evaluator_versions")
    assert versions["config_hash"]["is_nullable"] == "NO"

    events = await _columns(pg, "regression", "regression_events")
    assert events["metric_name"]["is_nullable"] == "NO"
    assert events["detection_method"]["is_nullable"] == "NO"

    reports = await _columns(pg, "regression", "evaluation_reports")
    for column in ("report_type", "storage_key", "format"):
        assert reports[column]["is_nullable"] == "NO", f"{column} must be a required pointer"


async def test_regression_score_columns_are_wide_enough(pg):
    events = await _columns(pg, "regression", "regression_events")
    for column in ("baseline_score", "current_score", "score_delta",
                   "absolute_delta", "relative_delta"):
        assert events[column]["numeric_precision"] == 10, f"{column} must be DECIMAL(10,4)"
        assert events[column]["numeric_scale"] == 4


async def test_indexes_listed_in_the_design_exist(pg):
    required = [
        ("evaluation", "idx_eval_runs_created"),
        ("evaluation", "idx_eval_results_evaluator"),
        ("evaluation", "idx_evidence_type"),
        ("regression", "idx_regression_events_created"),
        ("identity", "idx_api_keys_user"),
        ("tracing", "idx_traces_start_time"),
        ("tracing", "idx_sessions_dataset_case"),
    ]
    for schema, index in required:
        found = await pg.fetchval(
            "SELECT 1 FROM pg_indexes WHERE schemaname = $1 AND indexname = $2;",
            schema, index,
        )
        assert found, f"index {schema}.{index} is missing"


async def test_evaluator_versions_get_a_config_hash_written(pg):
    missing = await pg.fetchval(
        "SELECT count(*) FROM evaluation.evaluator_versions WHERE config_hash IS NULL;"
    )
    assert missing == 0, "config_hash is what makes a run reproducible (FR-14)"


async def test_clickhouse_spans_table_matches_the_design(pg):
    """The section 7 column list, checked against the live ClickHouse instance."""
    res = httpx.post(
        CLICKHOUSE_URL,
        content=(
            "SELECT name, type FROM system.columns "
            "WHERE database='traject' AND table='spans' ORDER BY position FORMAT TSV"
        ),
        timeout=20,
    )
    res.raise_for_status()
    columns = [line.split("\t") for line in res.text.strip().splitlines()]
    names = [c[0] for c in columns]
    assert names == [
        "timestamp", "trace_id", "span_id", "parent_span_id", "project_id",
        "agent_version_id", "span_name", "span_kind", "event_type", "start_time",
        "end_time", "duration_ms", "model_provider", "model_name", "tool_name",
        "tool_arguments", "tool_result", "input_tokens", "output_tokens",
        "total_tokens", "estimated_cost", "status", "error_type", "error_message",
        "attributes", "events", "resource_attributes",
    ]
    types = dict(columns)
    assert types["project_id"] == "UUID"
    assert types["span_kind"] == "LowCardinality(String)"
    assert types["estimated_cost"] == "Float64"

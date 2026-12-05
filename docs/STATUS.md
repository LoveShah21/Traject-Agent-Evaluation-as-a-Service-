# Traject PRD Implementation Status

This document maps every functional requirement in `docs/PRD.md` to its current implementation status and verified file evidence.

## Functional Requirements Matrix

| ID | Requirement | Status | Evidence & Notes |
| :--- | :--- | :--- | :--- |
| FR-01 | Trace ingestion | Done | `apps/api/src/api/v1/traces.py`, `apps/api/src/api/services/trace_service.py` (OTLP JSON ingestion, inline or queued via `INGEST_MODE`, persisted to ClickHouse `spans` and PostgreSQL `tracing.traces`) |
| FR-02 | Normalization | Done | `packages/trajectory/src/traject_trajectory/normalizer.py`, `packages/schemas/src/traject_schemas/events.py` (`CanonicalEvent`, `SpanRecord`, `EventType`) |
| FR-03 | Session reconstruction | Done | `packages/trajectory/src/traject_trajectory/reconstruction.py`, `packages/trajectory/src/traject_trajectory/hasher.py` (parent-child ordering with timestamp and `span_id` tie-breaker, SHA-256 `trajectory_hash`) |
| FR-04 | Golden datasets | Done | `apps/api/src/api/v1/datasets.py`, `apps/api/src/api/services/dataset_service.py`, `infra/postgres/migrations/011_agent_meta_and_dataset_labels.sql` (immutable `DatasetVersion` with `manifest_hash`, `DatasetCase` JSONB round-trip, human `labels` and `annotator_metadata` with `PATCH` endpoint) |
| FR-05 | Trajectory matching | Done | `packages/trajectory/src/traject_trajectory/matcher.py` (`EXACT`, `PARTIAL`, `SEMANTIC`, and `CONSTRAINT` match modes) |
| FR-06 | Deterministic evaluators | Done | `packages/evaluator-sdk/src/traject_evaluator_sdk/evaluators/` (`TrajectoryEvaluator`, `ExactMatchEvaluator`, `ToolCorrectnessEvaluator`, `SafetyPolicyEvaluator`, `JsonSchemaEvaluator`, `LatencyEvaluator`, `TokenCostEvaluator`; versioned resolution via `_resolve_evaluator_configs`) |
| FR-07 | LLM judge | Partial | `packages/evaluator-sdk/src/traject_evaluator_sdk/evaluators/llm_judge.py` (structured rubric prompt, `require_real_judge` strict failure flag, and OpenAI/Anthropic provider calls verified with mocked provider in `tests/unit/test_statistics_and_judge.py`; falls back to deterministic heuristic when `require_real_judge` is false and no API key is configured; not run against a live paid LLM API) |
| FR-08 | Evaluation runs | Done | `apps/api/src/api/v1/evaluations.py`, `apps/api/src/api/services/evaluation_service.py`, `apps/worker/src/worker/tasks/eval_tasks.py` (`202 PENDING` async enqueue to `REDIS_EVAL_STREAM_KEY`, worker `XAUTOCLAIM` + `RUNNING -> COMPLETED/FAILED`, idempotent retries, DLQ, idempotency keys, `/api/v1/runs` aliases, input-match fallback, and recurring `/api/v1/schedules`) |
| FR-09 | Aggregation | Done | `packages/regression/src/traject_regression/statistics.py` (per-case weighted composite scores, `ScoreDistribution`, fixed-seed bootstrap 95% CIs, Welch t-test, Cohen d) |
| FR-10 | Regression detection | Done | `packages/regression/src/traject_regression/spc.py`, `packages/regression/src/traject_regression/rca.py`, `apps/api/src/api/services/regression_service.py` (Shewhart 3-sigma limits excluding regressed runs, Western Electric rules, EWMA and CUSUM detectors, pinned baseline selection, and metadata-prioritized 4D RCA) |
| FR-11 | Dashboard | Partial | `apps/web/src/app/page.tsx`, `apps/web/src/app/api/v1/[...path]/route.ts`, `apps/web/src/components/` (server-side API proxy keeping credentials out of client JS, live project/agent selectors, SPC trend chart, run comparison, session drill-down, dataset/version creation, human label toggle, evaluator listing, trigger-run polling; HTTP proxy verified, but live browser UI rendering not visually checked because Chrome remote debugging was unavailable) |
| FR-12 | Reporting | Partial | `packages/regression/src/traject_regression/report.py`, `apps/api/src/api/services/storage_service.py`, `apps/api/src/api/v1/regressions.py` (JSON, Markdown, and CSV reports written to MinIO/S3 object storage; PDF export is not implemented) |
| FR-13 | RBAC | Partial | `apps/api/src/api/core/security.py`, `infra/postgres/migrations/007_phase5_api_keys_rbac.sql` (API-key SHA-256 auth, `OWNER > ADMIN > ENGINEER > VIEWER` role enforcement, and cross-workspace isolation on reads, writes, comparisons, webhooks, and OTLP spans; OIDC/JWT user login deferred) |
| FR-14 | Auditability | Done | `apps/api/src/api/services/evaluation_service.py`, `packages/regression/src/traject_regression/statistics.py` (immutable `DatasetVersion` `manifest_hash`, `EvaluatorVersion` `config_hash`, fixed bootstrap seed `20260903`, `evaluation_evidence` pointers) |

## Verification Summary

- `ruff check .`: passes with zero lint errors.
- `pytest tests/unit/ -v`: 88 unit tests pass.
- `pytest tests/integration/test_live_stack.py -m integration -v`: 8 live-stack integration tests pass against clean Docker Compose (`postgres`, `clickhouse`, `redis`, `minio`, `otel-collector`, `api`, `worker`, `web`).
- `npm run lint` and `npm run build` in `apps/web`: pass with zero errors.
- `benchmarks/run_benchmark.py --live-stack`: runs 380 synthetic traces (2261 spans) through the live OTLP collector and Compose stack, writing `docs/BENCHMARK_REPORT.md` and SVG charts.

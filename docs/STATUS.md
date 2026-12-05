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
| FR-06 | Deterministic evaluators | Done | `packages/evaluator-sdk/src/traject_evaluator_sdk/evaluators/` (`TrajectoryEvaluator`, `ExactMatchEvaluator`, `ToolCorrectnessEvaluator`, `SafetyPolicyEvaluator`, `JsonSchemaEvaluator`, `LatencyEvaluator`, `TokenCostEvaluator`, `CustomRuleEvaluator` with validated non-executable JSON rules; versioned resolution via `_resolve_evaluator_configs`) |
| FR-07 | LLM judge | Partial | `packages/evaluator-sdk/src/traject_evaluator_sdk/evaluators/llm_judge.py` (structured rubric prompt, `require_real_judge` strict failure flag, stored version resolution in `tests/unit/test_missing_behaviors.py`, and OpenAI/Anthropic provider calls verified with mocked HTTP provider; not run against a live paid LLM API) |
| FR-08 | Evaluation runs | Done | `apps/api/src/api/v1/evaluations.py`, `apps/api/src/api/services/evaluation_service.py`, `apps/worker/src/worker/tasks/eval_tasks.py` (`202 PENDING` async enqueue to `REDIS_EVAL_STREAM_KEY`, worker `XAUTOCLAIM` + `RUNNING -> COMPLETED/FAILED`, idempotent retries, DLQ, idempotency keys, `/api/v1/runs` aliases, unambiguous input-match fallback, and recurring `/api/v1/schedules`) |
| FR-09 | Aggregation | Done | `packages/regression/src/traject_regression/statistics.py` (per-case weighted composite scores, `ScoreDistribution`, fixed-seed bootstrap 95% CIs, Welch t-test, Mann-Whitney U test, Cohen d) |
| FR-10 | Regression detection & version change attribution | Partial | `packages/regression/src/traject_regression/spc.py`, `packages/regression/src/traject_regression/rca.py`, `apps/api/src/api/services/regression_service.py` (Shewhart 3-sigma limits, Western Electric, EWMA, CUSUM, and paired per-case Wilcoxon + `d>=0.05` gating; meets the 5% FP budget with `0.0%` unseen FP rate [0.0%, 3.7%] across 100 null runs, but live-stack unseen detection rate is `6.2%` [2.7%, 13.8%] and version change attribution achieves `26.2%` (21/80) without metadata hints vs `56.2%` (45/80) with metadata) |
| FR-11 | Dashboard | Done | `apps/web/src/app/page.tsx`, `apps/web/src/app/api/v1/[...path]/route.ts`, `apps/web/src/app/api/auth/session/route.ts`, `apps/web/e2e/dashboard.spec.ts` (session-authenticated server-side proxy with method/path allowlists, zero API keys in built JS bundles, live project/agent selectors, SPC trend chart, run comparison, session drill-down, dataset/version creation, human label toggle, evaluator listing, trigger-run polling; verified end-to-end with headless Playwright Chromium and screenshots in `docs/screenshots/`) |
| FR-12 | Reporting | Done | `packages/regression/src/traject_regression/report.py`, `apps/api/src/api/services/storage_service.py`, `apps/api/src/api/v1/regressions.py` (JSON, Markdown, and CSV reports written to MinIO/S3 object storage; PDF export is optional and not required by the PRD) |
| FR-13 | RBAC | Partial | `apps/api/src/api/core/security.py`, `infra/postgres/migrations/007_phase5_api_keys_rbac.sql` (API-key SHA-256 auth, `OWNER > ADMIN > ENGINEER > VIEWER` role enforcement, and cross-workspace isolation on reads, writes, comparisons, webhooks, and OTLP spans verified in `tests/unit/test_rbac.py` and live-stack `tests/integration/test_live_stack.py`; OIDC/JWT user login deferred) |
| FR-14 | Auditability | Done | `apps/api/src/api/services/evaluation_service.py`, `packages/regression/src/traject_regression/statistics.py` (immutable `DatasetVersion` `manifest_hash`, `EvaluatorVersion` `config_hash`, fixed bootstrap seed `20260903`, `evaluation_evidence` pointers) |

## Verification Summary

- `ruff check .`: passes with zero lint errors.
- `pytest tests/unit/ -v`: 97 unit tests pass.
- `pytest tests/integration/test_live_stack.py -m integration -v`: 9 live-stack integration tests pass against clean Docker Compose (`postgres`, `clickhouse`, `redis`, `minio`, `otel-collector`, `api`, `worker`, `web`).
- `npm run lint`, `npm run build`, and `npm run test:e2e` (headless Playwright Chromium) in `apps/web`: pass with zero errors; 15 built client JS bundles scanned with 0 API key leaks.
- `benchmarks/run_benchmark.py --live-stack`: 185-run unseen held-out benchmark (20 cases/run, 3,700 traces, 22,180 OTLP spans) against the live Docker Compose stack using frozen dev settings (`seeds 101..105, 201..250, 300..379`), plus dev detector comparison and 4-condition version change attribution ablation in `docs/BENCHMARK_REPORT.md`.
- `benchmarks/profile_endpoints.py`: 30 iterations per endpoint against the live Compose stack (`POST /api/v1/comparisons` p50 `53.13 ms`, p95 `62.42 ms`; read endpoints p50 `6.91 ms` to `17.07 ms`).

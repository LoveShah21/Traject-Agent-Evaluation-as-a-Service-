# Traject Testing Strategy, Requirements & Case Inventory

This document summarizes every testing requirement, test layer, test file, and CI gate in **Traject**, along with presentation talking points and honest verification boundaries.

---

## 1. Testing Pyramid & Requirements

| Layer | Purpose | Dependencies | Execution Command | Current Verified Count |
| :--- | :--- | :--- | :--- | :--- |
| **1. Static Analysis (Lint)** | Catch syntax, undefined names, unused imports, and import ordering (`E4, E7, E9, F, I` in Python; Next.js ESLint in TypeScript). | None | `ruff check .` and `cd apps/web && npm run lint` | `0` errors |
| **2. Offline Unit & In-Process E2E** | Verify trajectory math, evaluators, SPC/EWMA/CUSUM/Wilcoxon, RBAC, worker retry/DLQ logic, and full API lifecycle without external DBs. | None (in-memory stores & mocked HTTP judge) | `pytest tests/ -v` (`addopts = "-m 'not integration'"`) | `98 passed` (`10` unit files + `1` in-process E2E) |
| **3. Live-Stack Integration** | Verify real OTLP -> Collector -> API -> ClickHouse + Postgres -> Redis -> Worker -> MinIO -> Webhook flow and cross-workspace isolation. | Full Docker Compose stack (8 services) | `make test-integration` (`pytest tests/integration/test_live_stack.py -m integration -v`) | `11 passed` |
| **4. Schema Conformance** | Verify live Postgres 6 schemas, enum domains, indexes, `config_hash`, and ClickHouse `spans` columns match `DATABASE_DESIGN.md`. | Live Postgres + ClickHouse | `pytest tests/integration/test_schema_conformance.py -m integration -v` | `9` tests defined |
| **5. Frontend Build & Playwright E2E** | Verify Next.js production build compiles, anonymous proxy requests return `401`/`405`, authenticated UI renders real data, and `0` API keys leak into JS bundles. | Live stack + Playwright Chromium | `cd apps/web && npm run build && npm run test:e2e` | `2 passed` + `0` key hits across `13` JS chunks |
| **6. Migration Idempotency** | Verify PostgreSQL (`011`) and ClickHouse (`001`) migrations run safely on existing populated volumes without deleting data. | Populated Postgres + ClickHouse volumes | `psql` / `clickhouse-client --multiquery` | Verified (`10` PG rows, `97 -> 97` CH spans) |
| **7. Live-Stack Perturbation Benchmark** | Measure reconstruction, detection rate, FP rate, and attribution across frozen dev (`210` runs) and unseen (`210` runs) suites. | Full Docker Compose stack | `make benchmark` (`python benchmarks/run_benchmark.py --live-stack`) | `4,200` unseen traces (`100.0%` recon, `90.0%` det, `3.0%` FP) |

---

## 2. Offline Suite Inventory (`98` Tests)

Configured in `pyproject.toml` (`addopts = "-m 'not integration'"` deselects the `20` `@pytest.mark.integration` tests by default).

### `tests/unit/` (`97` tests across `10` files)
1. **`test_foundation.py` (`4` tests):** Canonical event creation, trajectory reconstruction & SHA-256 hash, basic regression detection, `/health` endpoint.
2. **`test_trace_pipeline.py` (`4` tests):** `parse_otlp_resource_spans`, trace ingestion & session explorer API, projects/agents API, reference-agent trace pipeline E2E.
3. **`test_evaluation_core.py` (`15` tests):** `TrajectoryMatchEvaluator` (`EXACT`, `PARTIAL`, `SEMANTIC`, `CONSTRAINT`), `SafetyPolicyEvaluator`, `ExactMatchEvaluator`, `ToolCorrectnessEvaluator`, dataset versioning, `JsonSchemaEvaluator`, `LatencyEvaluator`, `TokenCostEvaluator`, `require_real_judge=true` error handling, unknown `code_ref` rejection, OTel GenAI attribute normalization, unambiguous input-match fallback & schedules, `CustomRuleEvaluator` validation, and harmless-variant (`search_web`, `cache_lookup`, recovered retry) vs real-failure scoring.
4. **`test_evaluation_runs.py` (`2` tests):** `LLMJudgeEvaluator` unit check and full evaluation run E2E.
5. **`test_regression_engine.py` (`8` tests):** SPC limits & Western Electric rules, RCA engine, Markdown report generation, regression pipeline API E2E, EWMA & CUSUM sustained mild drop detection, RCA metadata priority, zero-variance / min-sample / sustained / bounded stats guards, and paired alert decision + `primary_cause="NONE"` on non-regressions.
6. **`test_statistics_and_judge.py` (`19` tests):** `summarize_scores` distribution & empty-run handling, reproducible bootstrap mean & delta CIs, `cohens_d` undefined guard, `welch_p_value`, `compare_runs` statistical vs practical significance, noise resistance, skipping null/unparseable scores, heuristic vs provider selection, config key precedence, structured JSON grade parsing & rejection, and mocked OpenAI provider HTTP call recording model/grade.
7. **`test_async_evaluation.py` (`3` tests):** `POST /evaluation-runs` returning `202 PENDING` + Redis enqueue, worker retry & dead-lettering (`traject:evals:dlq`), and `/comparisons`, `/runs/{id}/sessions`, `/alerts`, and CSV export.
8. **`test_bugfix_regressions.py` (`20` tests):** Regression tests for OTel collector JSON route, JSONB round-trip & encoder (`UUID`/`datetime`/`Decimal`), `WRONG_TOOL` vs `MISSING_EVENT` evidence population, type-safe `run_id` comparison, SPC full-collapse & severity mapping, session ID resolution, span deduplication, MinIO report storage key layout, `EvidenceType.LOW_CONFIDENCE`, `get_agent_version`, `GET /evaluators`, queued `INGEST_MODE`, and fail-loud DB configuration.
9. **`test_missing_behaviors.py` (`4` tests):** Stored `EvaluatorVersion` LLM judge execution with mocked provider, retry idempotency without duplicate results + ambiguous input staying `SKIPPED`, failed trace batch retry & DLQ, and `XAUTOCLAIM` idle-threshold protection against stealing active jobs.
10. **`test_rbac.py` (`10` tests):** Role hierarchy (`OWNER > ADMIN > ENGINEER > VIEWER`), unknown role denial, `require_role` `403`, SHA-256 API key storage, write/read router RBAC dependencies, cross-workspace denial (`403`), workspace-scoped project listing, and `EMAIL` webhook kind rejection (`400`).
11. **`test_reference_agent.py` (`8` tests):** Calculator, search, and retrieval tools, OTel span emission, error scenario spans, all benchmark scenarios, deterministic seeded perturbations across all `PerturbationType`s, and `NOISE` benign variation.

### `tests/integration/test_full_platform_e2e.py` (`1` test)
- `test_full_platform_lifecycle_e2e`: Full in-process lifecycle from project/agent/dataset/evaluator setup through OTLP ingestion, baseline run, regressed candidate run, SPC detection, `PROMPT_DRIFT` attribution, and report generation.

---

## 3. Live-Stack Integration & Schema Suites (`20` Tests)

- **`tests/integration/test_live_stack.py` (`11` tests, `@pytest.mark.integration`):**
  1. `test_health_ready_reflects_real_dependencies` (Postgres, ClickHouse, Redis, MinIO)
  2. `test_reference_agent_trace_reaches_postgres_and_clickhouse`
  3. `test_dataset_version_jsonb_round_trips_through_postgres`
  4. `test_evaluation_mismatch_produces_wrong_tool_evidence`
  5. `test_regression_is_detected_and_dispatched_to_a_webhook`
  6. `test_rbac_is_enforced_by_the_running_api`
  7. `test_metrics_endpoint_publishes_the_named_platform_metrics`
  8. `test_regression_event_carries_the_statistical_comparison` (expects `3 * len(case_keys)` pooled baseline observations)
  9. `test_cross_workspace_denial_on_live_stack` (`403` on cross-workspace reads and OTLP ingestion)
  10. `test_submillisecond_sibling_spans_reconstruct_in_execution_order` (reverse `span_id`s `< 1 ms` apart)
  11. `test_legacy_zero_ns_and_mixed_spans_fallback` (`start_time_ns = 0` + mixed old/new rows + upgraded volume check)
- **`tests/integration/test_schema_conformance.py` (`9` tests, `@pytest.mark.integration`):**
  Verifies all 6 Postgres schemas (`identity`, `core`, `tracing`, `datasets`, `evaluation`, `regression`), custom enum domains, `evaluation_run_evaluators`, nullability, numeric precision, indexes, `config_hash`, and ClickHouse `traject.spans` schema.

---

## 4. Frontend & Security Verification (`apps/web`)

- **Playwright E2E (`apps/web/e2e/dashboard.spec.ts`, `2` tests):**
  1. `anonymous requests cannot read or write through proxy`: asserts `GET /api/v1/projects` -> `401`, `POST /api/v1/datasets` -> `401`, `PUT /api/v1/projects` -> `405`.
  2. `authenticated user sees real data across all dashboard views and screenshots are captured`: signs in via `/api/auth/session`, verifies allowlisted vs disallowed (`/api/v1/unknown-admin-route` -> `403`) proxy paths, captures all 6 dashboard views (`docs/screenshots/01_overview.png` .. `06_evaluators.png`), and asserts no `traject_dev_engineer_key` appears in page HTML/scripts.
- **Built Bundle Key Scan:** Scans `apps/web/.next/static/chunks/*.js` (`13` chunks, `0` API key hits).

---

## 5. CI Pipeline (`.github/workflows/ci.yml`)

Runs on every push and pull request:
1. `lint`: `ruff check .` (Python 3.11)
2. `unit-tests`: installs editable workspace packages + runs `pytest tests/ -v` (`98` offline tests)
3. `frontend-build`: `npm ci`, `npm run lint`, `npm run build` (`NEXT_PUBLIC_API_URL=/api/v1`)
4. `integration-tests` (`needs: [lint, unit-tests]`): `docker compose up -d --build`, waits for all 8 services healthy, verifies `/health/ready`, and runs `test_live_stack.py` inside `traject-tests:local`.

---

## 6. Presentation Notes & Honest Testing Boundaries

- **Synthetic Benchmark Corpus:** Benchmark tests (`4,200` unseen traces) use synthetic traces from `apps/reference-agent`, not live production traffic.
- **LLM Judge:** Verified with mocked HTTP provider tests (`test_statistics_and_judge.py`, `test_missing_behaviors.py`), not live paid OpenAI/Anthropic API calls in CI.
- **Attribution Testing:** Tested across 4 unseen ablation conditions (`78.8%` with metadata, `75.0%` evidence-only, `100.0%` dual-cause top-2), while explicitly documenting the `3/17` (`17.6%`) tool-schema confusion with `RETRIEVAL_DRIFT`.

# Traject — Architecture & Implementation Decisions (ADR) Log

This document records key design decisions, schema adaptations, and deviations from the baseline specifications (`PRD.md`, `SYSTEM_DESIGN.md`, `DATABASE_DESIGN.md`), along with their rationale.

---

## Decision 001: Monorepo Structure & Package Management
- **Date**: 2026-08-29
- **Context**: Traject is designed as a modular monolith with asynchronous workers (System Design §24.1) comprising backend services (`apps/api`, `apps/worker`, `apps/reference-agent`), shared packages (`packages/schemas`, `packages/trajectory`, `packages/evaluator-sdk`, `packages/regression`), and frontend (`apps/web`).
- **Decision**: Use standard Python editable workspace packages (`pyproject.toml` with `pip install -e` / `uv`) for Python apps and packages, and npm / Next.js for `apps/web`.
- **Status**: Accepted

---

## Decision 002: Docker Compose & Infrastructure Topology
- **Date**: 2026-08-29
- **Context**: System Design §24.8 mandates ClickHouse as the default trace store from Day 1 alongside PostgreSQL and Redis.
- **Decision**: Docker Compose defines `postgres` (PostgreSQL 16), `clickhouse` (ClickHouse 24.3), `redis` (Redis 7), `otel-collector` (OpenTelemetry Collector Contrib), `api` (FastAPI), `worker` (async background consumer), and `web` (Next.js dashboard).
- **Status**: Accepted

---

## Decision 003: Phased Database Migration Strategy
- **Date**: 2026-08-29
- **Context**: System Design §24.7 and `DATABASE_DESIGN.md` §0 define a phase-by-phase schema rollout:
  - Phase 1-2: `core.*`, `tracing.*` (plus minimal `identity.users` record to satisfy `created_by` references).
  - Phase 3: `datasets.*` (attaching `fk_sessions_dataset_case`).
  - Phase 4: `evaluation.*`.
  - Phase 5: `regression.*`.
  - Phase 8: `identity.workspace_members` RBAC.
- **Decision**: Implement numbered SQL migrations in `infra/postgres/migrations/` matching the phase rollout exactly.
- **Status**: Accepted

---

## Decision 004: Root Cause Analysis (RCA) Engine — Scope Addition Beyond System Design §12
- **Date**: 2026-09-03
- **Context**: `SYSTEM_DESIGN.md` §12 specifies the Regression Engine as statistical only — mean/median delta with bootstrap confidence intervals, pass-rate comparison, EWMA/CUSUM, and Shewhart-style control limits. It does not specify any causal attribution component.
- **Decision**: `packages/regression/src/traject_regression/rca.py` adds a four-dimension attribution engine (Prompt Drift, Model Drift, Tool Interface Shift, Knowledge Retrieval Drift) whose output is persisted to `regression.regression_events.root_cause_analysis` (JSONB) and rendered into the Markdown report.
- **Rationale**: SPC answers "did something get worse"; it does not answer "why", which is the question the SRE/platform persona in `PRD.md` §5 actually needs. The attribution is heuristic (derived from evidence-type counts across failing results), not causal inference, and is presented as a diagnostic hint rather than a verdict.
- **Deviation from spec**: Additive. It does **not** replace the SPC detectors, which remain in `spc.py`.
- **MVP or extension**: **MVP**. The RCA summary is what the regression alert payload and the dashboard's incident view both render, so removing it would leave the SRE persona with a severity and a number and no starting point. It is additive to, not a replacement for, the SPC detectors.
- **Relationship to SPC**: strictly downstream. SPC decides *whether* a run regressed (control limits, Western Electric rules, absolute-drop override) and sets the severity; RCA then reads the failing results' evidence types and attributes the failure across its four dimensions. RCA never changes the regression verdict.
- **Known gap when this was written**: the §12 statistical detectors were not on the live path — no bootstrap confidence intervals at all, and `engine.detect_regression` (Welch t-test) existed but was never called — so `effect_size`, `p_value`, `confidence_lower` and `confidence_upper` were permanently NULL.
- **Update (2026-09-03)**: that gap is **closed** by Decision 009. Bootstrap confidence intervals, Welch's t-test, Cohen's d, per-run distributions and pass-rate comparison are now computed on the live path and persisted. What remains missing from §12 is EWMA/CUSUM sequential monitoring; only Shewhart control limits and the Western Electric rules are implemented.
- **Attribution is heuristic, not causal**: the weights come from counting evidence types across failing results. A high `tool_shift` score means "most failures were tool mismatches", not "a tool interface change caused this". The report presents it as a diagnostic hint.
- **Status**: Accepted.

---

## Decision 005: Evaluation Reports Stored In-Row in PostgreSQL, Not Object Storage
- **Date**: 2026-09-03
- **Context**: `DATABASE_DESIGN.md` §0 and §5 specify object storage (S3/MinIO) at `reports/run_<id>/{report.json, report.csv, report.pdf}`, with `regression.evaluation_reports` holding a **pointer only** — "never store the report body in Postgres" — via `storage_key VARCHAR(500) NOT NULL`, `report_type NOT NULL`, `format NOT NULL`.
- **Decision**: No object storage service is deployed. `docker-compose.yml` contains no S3/MinIO service and no code references `boto3`/`minio`/`s3`. Report bodies are written directly into `regression.evaluation_reports` as `report_markdown TEXT` and `summary JSONB`.
- **Deviation from spec**: Material. Three consequences:
  1. `storage_key`, `report_type` and `format` were relaxed to NULLable in migration `005_phase6_hardening_rbac.sql` and are never written — every row has them NULL.
  2. The "pointer only" rule in §5 is violated; report bodies live in the control-plane database.
  3. No CSV or PDF format is produced; only Markdown and JSON.
- **Rationale**: Avoided adding a seventh compose service during MVP build-out. This is a cost/scope trade, not a design improvement.
- **Remediation**: add MinIO to `docker-compose.yml`, write report artefacts to `reports/run_<id>/`, store the returned key in `storage_key`, and restore the NOT NULL constraints.
- **Status**: Accepted as a temporary deviation; scheduled for reversal.

### Decision 005 — Resolution (2026-09-03)

The deviation above is **closed**. MinIO was added to `docker-compose.yml` as the
local S3-compatible object store, and report artifacts now follow
`DATABASE_DESIGN.md` §5:

- `apps/api/src/api/services/storage_service.py` writes each artifact to
  `reports/run_<id>/report.<format>` in the `traject-reports` bucket.
- `regression.evaluation_reports` stores one pointer row per (run, format) with
  `report_type`, `storage_key` and `format` populated; migration
  `006_phase3_report_object_storage.sql` restores their NOT NULL contract and
  replaces `UNIQUE (evaluation_run_id)` with `UNIQUE (evaluation_run_id, format)`.
- `summary` and `report_markdown` are no longer written. They are retained as
  deprecated, commented columns rather than dropped, so existing rows are not
  destroyed; the two columns should be removed once no deployment depends on them.
- `GET /api/v1/reports/{run_id}` returns the pointer list and streams the bodies
  back out of object storage.
- `/health/ready` now includes an `object_storage` check, so the store being
  unreachable makes the API report degraded rather than silently losing reports.

Formats emitted are `json` and `md`. `csv` and `pdf` from §5's example key layout
are **not** produced; the pointer table supports them but no generator exists.

Production deployments point `OBJECT_STORAGE_ENDPOINT` at a managed S3-compatible
service instead of MinIO; no code change is required.

---

## Decision 006: API-Key RBAC for the MVP, OIDC Deferred
- **Date**: 2026-09-03
- **Context**: `SYSTEM_DESIGN.md` §15 requires "JWT/OIDC authentication for users and service credentials for ingestion" plus "workspace/project-level authorization on every resource query". `PRD.md` §19's scope note narrows the MVP to "a single workspace, API-key-auth mode for milestones 1-6, with RBAC/OIDC ... completed in the Hardening phase". Before this change the API had no `securitySchemes`, no `Depends`, and no endpoint that could return 401 or 403 — `identity.workspace_members` existed but nothing consumed it.
- **Decision**: Implement the API-key half of §15 now and defer OIDC.
  - `identity.api_keys` (migration `007_phase5_api_keys_rbac.sql`) stores SHA-256 key hashes; plaintext keys are never persisted.
  - `apps/api/src/api/core/security.py` resolves `Authorization: Bearer <key>` to a user, then to that user's `identity.workspace_members` role for the workspace owning the project named in the request path, query or body.
  - Role hierarchy OWNER > ADMIN > ENGINEER > VIEWER. Read routes require VIEWER; every write route (project/agent/dataset/evaluator creation, evaluation runs, webhook registration, regression acknowledgment, OTLP ingestion) requires ENGINEER.
  - `/health` and `/health/ready` stay unauthenticated so Kubernetes probes work.
  - The OTel Collector authenticates to the ingestion route with a dedicated service credential (`TRAJECT_INGEST_API_KEY`), matching §15's "service credentials for ingestion".
- **Deviations from spec, stated plainly**:
  1. **No OIDC/JWT.** There is no login flow, token issuance, expiry or refresh. Keys are long-lived bearer secrets.
  2. **The dashboard's key is visible to the browser.** Next.js inlines `NEXT_PUBLIC_*` at build time, so the key baked into the web image is readable by anyone who loads the page. It defaults to the ENGINEER key so the acknowledge action works. This is acceptable only for a local/demo deployment; closing it requires the OIDC login flow, after which the browser holds a short-lived user token instead.
  3. **Development keys are committed.** Migration 007 seeds four known keys, documented in `.env.example`. They must be rotated or removed before any real deployment.
  4. **`AUTH_ENABLED=false` disables all checks.** It exists for single-user local development and for the in-process test suite, which has no database to resolve a key against. It defaults to `true`.
- **Not implemented from §15**: encryption at rest/in transit, secret-manager storage for LLM keys, trace attribute redaction, and audit logging of permission changes.
- **Status**: Accepted as the MVP position; OIDC is the follow-up that closes deviations 1 and 2.

---

## Decision 007: Schema Reconciliation — What Was a Bug, What Was Design Evolution
- **Date**: 2026-09-03
- **Context**: The 2026-09-03 audit diffed the live Postgres schema against `DATABASE_DESIGN.md` §1-6 table by table. Every deviation is classified below. Bugs were fixed in migration `008_phase9_schema_reconciliation.sql`; intentional divergences are recorded here so nothing is left unexplained.

### Fixed as bugs (migration 008)

| Deviation | Why it was a bug |
|---|---|
| `evaluation.evaluator_type`, `run_status`, `result_status` ENUMs never created; three columns free-text | §4 constrains these domains. Nothing stopped an invalid `evaluator_type` being written, and the code was writing `TRAJECTORY`/`BUILTIN`, neither of which is in the domain. Existing values are normalised onto `DETERMINISTIC`/`LLM_JUDGE`/`COMPOSITE` before the type change. |
| `evaluation_run_evaluators.is_required` missing | §4 defines it as "failing this evaluator fails the case regardless of composite score". Without the column that rule was unimplementable. Now added **and** honoured by the scoring path. |
| `evaluation_run_evaluators.created_at` missing | Plain omission. |
| `evaluation_runs.dataset_version_id` NOT NULL | §4 makes it nullable "for pure production monitoring runs". The NOT NULL made FR-09's production-monitoring mode impossible. |
| `evaluation_runs.run_type` nullable and never written | §4 marks it NOT NULL. Backfilled to `CANDIDATE`, defaulted, enforced, and now set by the API (`run_type` on the create-run request). |
| `evaluation_results.score` / `duration_ms` NOT NULL | §4: "NULL if status is ERROR/SKIPPED". A crashed evaluator could not be recorded honestly — it had to be given a fabricated score. |
| `evaluator_versions.config_hash` nullable and never written | §4 marks it NOT NULL; it is the fingerprint that makes a run reproducible (FR-14). Backfilled from existing configuration and now computed on write. |
| `regression_events.severity` varchar despite `regression.severity` existing | The enum was created in migration 005 and then not used, so out-of-domain values (`WARNING`) were being stored. |
| `regression_events.metric_name` / `detection_method` nullable | §5 marks both NOT NULL. |
| `regression_events` score columns `numeric(5,4)` | §5 specifies `DECIMAL(10,4)`. `numeric(5,4)` cannot hold a metric outside 0-1, so any non-normalised metric would overflow. Widened. |
| Four missing indexes | `idx_eval_runs_created`, `idx_eval_results_evaluator`, `idx_evidence_type`, `idx_regression_events_created` are all listed in §4-5 and were absent. |

### Intentional divergence, kept

| Deviation | Rationale |
|---|---|
| `datasets.dataset_case_steps` not created | §3 explicitly defers it: "Only build this once the trajectory matcher needs row-level SQL queries". The matcher reads the `expected_trajectory` JSONB. Build it when a query needs it. |
| `regression_events.baseline_score` / `current_score` instead of §5's `baseline_value` / `candidate_value` | A rename only; same semantics and now the same `DECIMAL(10,4)` type. `*_score` reads better alongside `score_delta` and the API surface. Renaming back would be churn with no benefit. |
| Extra columns on `regression_events`: `project_id`, `baseline_run_id`, `evaluator_id`, `regression_type`, `root_cause_analysis`, `acknowledged`, `acknowledged_by`, `acknowledged_at` | `project_id` and `baseline_run_id` avoid a join for the two most common queries; the acknowledgment trio implements the dashboard workflow in PRD §19; `root_cause_analysis` stores the RCA output (Decision 004). |
| Extra columns on `evaluation_runs`: `name`, `trigger`, `overall_score`, `is_regression` | `name` and `trigger` are UI/provenance fields. `overall_score` and `is_regression` are denormalised for the run list, which would otherwise aggregate `evaluation_results` on every dashboard load. |
| Extra columns on `evaluation_results`: `dataset_case_id`, `metadata` | `dataset_case_id` makes "which case failed" a lookup rather than a join through sessions. `metadata` holds evaluator-specific detail (match mode, observed/expected step counts) without a migration per evaluator, which is exactly the genericity §4 asks for. |
| Extra columns on `evaluator_versions`: `code_ref`, `rubric` | `code_ref` selects the built-in evaluator implementation; `rubric` is the LLM-judge rubric §4 mentions in prose but does not give a column for. |
| Extra columns on `evaluators`: `is_builtin`, `created_by` | Distinguishes seeded evaluators from user-defined ones; `created_by` matches the pattern used by every other versioned table. |
| `evaluation_evidence.field_path` is `TEXT`, not `VARCHAR(255)` | In PostgreSQL `text` and `varchar(n)` are the same type with the same performance; the length cap adds no storage or speed benefit and can only truncate a deep `field_path`. |
| Index names shortened (`idx_evidence_result` → `idx_eval_evidence_result`, `idx_eval_runs_agent_ver` → `idx_eval_runs_agent`, `idx_eval_runs_dataset_ver` → `idx_eval_runs_dataset`, `idx_reports_run` → `idx_eval_reports_run`, `idx_regression_events_run` → `idx_reg_events_run`) | Same table and same columns. Cosmetic. |
| Additional indexes not in the design (`idx_eval_results_case`, `idx_alert_webhooks_project`, `idx_dispatches_webhook`, `idx_reg_events_project`, `idx_reg_events_severity`) | Support the extra columns above and the dashboard's filter queries. §4's index list is a minimum, not a maximum. |

### Still outstanding

- `regression_events.effect_size` and `p_value` remain NULL. The Welch t-test in `packages/regression/src/traject_regression/engine.py` computes them but is not on the live path, and bootstrap confidence intervals from `SYSTEM_DESIGN.md` §12 are not implemented. Tracked in Decision 004.
- Migrations are applied by `docker-entrypoint-initdb.d`, which only runs on a **fresh** volume. There is no migration runner for an existing database; applying `00N_*.sql` to a running deployment is currently manual.
- **Status**: Accepted.

---

## Decision 008: LLM Judge — Provider-Backed, With an Honest Deterministic Fallback
- **Date**: 2026-09-03
- **Context**: The audit found that `LLMJudgeEvaluator` never called any model. It scored sessions with keyword heuristics while reporting `judge_model: "openai/gpt-4o-mini"` in result metadata — a claim the code could not support. FR-07 asks for "rubric-based structured judgement".
- **Decision**: Implement the real provider path *and* label the fallback truthfully.
  - `_grade_with_provider()` calls Anthropic Messages or OpenAI Chat Completions over HTTP with the rendered rubric prompt, and `_parse_grade()` extracts the structured `{score, confidence, rationale, criterion_scores}` object.
  - The provider is used when an API key is present — from the evaluator version's `config.api_key`, or `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`.
  - With no key, or if the call or parse fails, the evaluator falls back to the deterministic rubric heuristic and records `grader: "heuristic"`, `is_model_graded: false`, `judge_model: "heuristic/deterministic-rubric"`. It never names a model that was not called.
  - `judge_latency_ms` is recorded per result and exported as the `traject_judge_latency_seconds` histogram, labelled by grader (SYSTEM_DESIGN §16).
- **Verification status**: the fallback labelling and the grade parser are covered by tests. **The provider call path has not been executed against a real provider** — no API key is available in this environment. FR-07 is therefore reported as built-but-not-verified-live, not verified.
- **Deviation**: SYSTEM_DESIGN §15 requires LLM keys to live in a secret manager. They are currently read from process environment variables, which is acceptable when the platform runs under a secret-injection mechanism (the Kubernetes manifests use a Secret) but is not itself a secret manager integration.
- **Status**: Accepted.

---

## Decision 009: Statistical Comparison and Platform Metrics
- **Date**: 2026-09-03
- **Context**: Two gaps recorded as outstanding in Decision 004 and by the audit: `SYSTEM_DESIGN.md` §12 specifies "mean/median delta with bootstrap confidence intervals; pass-rate comparison ... both statistical and practical significance", and PRD FR-09 asks for "distributions and confidence intervals" — none of which existed on the live path, leaving `regression_events.effect_size` and `p_value` permanently NULL. §16 names seven platform metrics, none of which were published.
- **Decision**:
  - `packages/regression/src/traject_regression/statistics.py` adds per-run distributions (mean, median, std dev, quartiles, min/max, pass rate), bootstrap percentile confidence intervals for both the candidate mean and the baseline-to-candidate delta, Welch's t-test, and Cohen's d. `regression_service` now computes these from per-case scores and persists `effect_size`, `p_value`, `confidence_lower` and `confidence_upper` on every regression event, and attaches the full comparison to the report's `statistics` block.
  - The bootstrap uses a **fixed seed**, so a run's reported interval is reproducible. An evaluation platform that reports a different confidence interval each time it is asked the same question is not auditable (FR-14).
  - `cohens_d` returns **None**, not 0.0, when the pooled standard deviation is zero. A zero pooled spread with different means is an infinite standardised difference; reporting 0.0 would read as "no effect", the opposite of the truth.
  - `apps/api/src/api/core/metrics.py` publishes §16's metrics at `GET /metrics` in Prometheus format: `traject_traces_ingested_total`, `traject_spans_ingested_total`, `traject_ingestion_errors_total`, `traject_queue_lag`, `traject_evaluation_duration_seconds`, `traject_evaluator_runs_total` (from which evaluator_error_rate is derived), `traject_judge_latency_seconds`, `traject_regressions_detected_total`, `traject_alerts_dispatched_total`. Key log lines now carry project/agent-version/trace/session/run ids.
  - `/metrics` is unauthenticated alongside the health probes so an in-cluster scraper can reach it; restrict it at the ingress.
- **Not implemented from §16 and §17**: the platform's own OpenTelemetry instrumentation (API → queue → worker → evaluator trace propagation), ClickHouse materialized views for trend queries, and hash-based caching of immutable evaluation inputs. These remain outstanding.
- **Status**: Accepted.

---

## Decision 010: Asynchronous Evaluation Pipeline with Redis Streams, Retries, and Dead-Letter Queue
- **Date**: 2026-12-05
- **Context**: `POST /api/v1/evaluation-runs` previously executed evaluations synchronously inside the API request handler, blocking HTTP connections and risking timeouts on larger datasets.
- **Decision**:
  - When Redis is configured (`db_manager.redis_client`), `POST /api/v1/evaluation-runs` creates a `PENDING` run in PostgreSQL (honoring `Idempotency-Key` via migration `010_async_eval_idempotency.sql`), enqueues the job onto `REDIS_EVAL_STREAM_KEY`, and returns HTTP `202`.
  - `apps/worker/src/worker/main.py` shares its PostgreSQL, ClickHouse, and Redis connections with `api.core.database.db_manager` and consumes both `REDIS_STREAM_KEY` and `REDIS_EVAL_STREAM_KEY` using a Redis consumer group (`REDIS_CONSUMER_GROUP`).
  - `apps/worker/src/worker/tasks/eval_tasks.py` transitions runs from `PENDING` to `RUNNING`, and then to `COMPLETED` (after persisting regression events and report artifacts) or `FAILED`. Transient failures retry up to `MAX_EVAL_RETRIES` (default 3) before dead-lettering to `traject:evals:dlq`.
  - When Redis is not configured (offline unit test environments), `trigger_evaluation_run` executes inline so unit tests run without external broker dependencies.
- **Status**: Accepted.

---

## Decision 011: Quay MinIO Image and Benchmark Findings on Heuristic RCA
- **Date**: 2026-12-05
- **Context**: Docker Hub `minio/minio:RELEASE.2024-09-13T20-26-02Z` returned pull access denied from clean environments, blocking `docker compose up`. Additionally, running the 240-trace perturbation benchmark (`benchmarks/run_benchmark.py`) surfaced real behavior of the heuristic RCA engine.
- **Decision**:
  - Switched `docker-compose.yml` to `quay.io/minio/minio:RELEASE.2025-09-07T16-13-09Z`.
  - Recorded the benchmark findings transparently in `docs/BENCHMARK_REPORT.md`: trajectory reconstruction reached 100.0% (240/240), regression detection reached 87.5% (7/8 perturbed runs) with 0.0% false positives across 3 null runs, while heuristic RCA attribution accuracy was 14.3% because evidence-type counts (`wrong_tool`, `missing_event`) outweigh `prompt_hash` and `model_name` differentials in `rca.py`. Improving RCA weighting is tracked as future work rather than tuning heuristics to fit the synthetic benchmark.
- **Status**: Accepted.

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
- **Known gap accepted alongside this addition**: the statistical detectors specified in §12 that are *not* wired into the live path — bootstrap confidence intervals are not implemented at all, and `engine.detect_regression` (Welch t-test, `p_value`, `detection_method`) exists but is not called by `api/services/regression_service.py`. Consequently `regression.regression_events` columns `metric_name`, `effect_size`, `p_value`, `confidence_lower`, `confidence_upper` and `detection_method` are never populated.
- **Status**: Accepted, with the §12 statistical gap recorded above as outstanding.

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

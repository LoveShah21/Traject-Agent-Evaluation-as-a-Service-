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

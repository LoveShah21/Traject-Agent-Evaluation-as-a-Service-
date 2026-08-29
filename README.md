# Traject — Agent Evaluation-as-a-Service Platform

Traject evaluates LLM-agent behavior offline from emitted OpenTelemetry (OTLP) traces without replaying or re-executing the agent.

## Architecture

- **Control Plane**: FastAPI (`apps/api`) + PostgreSQL (`identity`, `core`, `datasets`, `evaluation`, `regression`, `tracing`).
- **Trace Data Plane**: ClickHouse (`spans` analytical engine) + OTel Collector.
- **Asynchronous Execution**: Redis Streams + Python Workers (`apps/worker`).
- **Evaluation Engine**: Trajectory normalizer & matcher (`packages/trajectory`), Evaluator SDK (`packages/evaluator-sdk`), SPC Regression engine (`packages/regression`).
- **Dashboard**: Next.js 14+ App Router (`apps/web`).
- **Reference Agent**: OTel-instrumented Python agent (`apps/reference-agent`).

## Quickstart

1. Start all infrastructure and application services:
   ```bash
   docker compose up -d
   ```

2. Check API health:
   ```bash
   curl http://localhost:8000/health
   ```

3. Run automated tests:
   ```bash
   pytest tests/ -v
   ```

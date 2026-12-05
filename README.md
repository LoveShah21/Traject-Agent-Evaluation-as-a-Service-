# Traject: Agent Evaluation-as-a-Service Platform

Traject evaluates LLM-agent behavior offline from emitted OpenTelemetry (OTLP) traces without replaying or re-executing the agent. It reconstructs canonical trajectories from raw spans, runs deterministic and LLM-as-judge evaluators against versioned golden datasets, detects quality regressions using Statistical Process Control (SPC) and Welch's t-test, and surfaces root-cause diagnostics in a Next.js dashboard.

## Architecture

```mermaid
flowchart LR
    Agent[Agent Under Test] -->|OTLP HTTP/JSON| OTel[OTel Collector]
    OTel -->|POST /api/v1/traces/otlp| API[FastAPI Control Plane]
    API -->|Raw Spans| CH[(ClickHouse)]
    API -->|Metadata, Datasets, Runs| PG[(PostgreSQL)]
    API -->|Eval & Trace Jobs| Redis[(Redis Streams)]
    Redis -->|Consumer Group| Worker[Python Eval Worker]
    Worker -->|Score & Evidence| PG
    Worker -->|JSON / MD / CSV Reports| MinIO[(MinIO / S3)]
    Web[Next.js Dashboard] -->|REST API| API
```

- **Control Plane (`apps/api`)**: FastAPI + PostgreSQL (`identity`, `core`, `datasets`, `evaluation`, `regression`, `tracing`) with API-key RBAC.
- **Trace Data Plane**: OpenTelemetry Collector + ClickHouse (`spans` analytical engine).
- **Asynchronous Execution (`apps/worker`)**: Redis Streams consumer group (`traject:evals:stream`, `traject:traces:stream`) with retries and dead-letter queue (`traject:evals:dlq`).
- **Evaluation & Regression Engine (`packages/*`)**: Trajectory normalizer and matcher (`packages/trajectory`), Evaluator SDK (`packages/evaluator-sdk`), SPC and statistical comparison engine (`packages/regression`), shared Pydantic schemas (`packages/schemas`).
- **Dashboard (`apps/web`)**: Next.js 14 App Router UI with project/agent selectors, SPC control chart, run comparison, session drill-down, dataset management, and async run polling.
- **Reference Agent (`apps/reference-agent`)**: OTel-instrumented Python agent with seeded perturbations for benchmarking.

## Dashboard

![Traject Dashboard Overview](docs/screenshots/dashboard_overview.png)

## Quickstart

1. Start all 8 infrastructure and application services:
   ```bash
   docker compose up -d --build
   ```

2. Verify API readiness:
   ```bash
   curl http://localhost:8000/health/ready
   ```

3. Open the dashboard at `http://localhost:3000` (API docs at `http://localhost:8000/docs`).

4. Run unit tests, live-stack integration tests, and the benchmark:
   ```bash
   make lint
   make test-unit
   make test-integration
   make benchmark
   ```

## Benchmark Results

Running `make benchmark` executes 240 traces across 20 golden cases (baseline, 3 null noise runs, and 8 perturbed runs across `prompt_change`, `model_swap`, `tool_schema_change`, and `retrieval_corpus_change` at mild and severe magnitudes). Full results and charts are in [docs/BENCHMARK_REPORT.md](docs/BENCHMARK_REPORT.md).

| Metric | Measured Result |
| :--- | :--- |
| Trajectory Reconstruction Accuracy | 100.0% (240/240 traces) |
| Regression Detection Rate | 87.5% (7/8 perturbed runs) |
| False-Positive Rate (Null Runs) | 0.0% (0/3 null runs) |
| RCA Attribution Accuracy | 14.3% (1/7 detected regressions) |
| Median Detection Latency | 75.60 ms |
| Ingestion Throughput | 953.7 traces/s (5642.8 spans/s) |
| Deterministic Rerun Check | Identical (PASS) |

## Limitations

- **Heuristic RCA Attribution**: The 4D root-cause attribution engine (`packages/regression/src/traject_regression/rca.py`) uses evidence-type counts combined with version metadata. In the benchmark, `wrong_tool` and `missing_event` evidence outweighed `prompt_hash` and `model_name` differences, yielding 14.3% primary-cause accuracy.
- **LLM Judge Live Verification**: `LLMJudgeEvaluator` calls OpenAI/Anthropic when an API key is configured (verified with a mocked HTTP provider test), and falls back to a deterministic rubric heuristic when no key is set.
- **Statistical Process Control Scope**: Shewhart 3-sigma limits and Western Electric rules are implemented; EWMA and CUSUM sequential monitoring are not implemented.
- **Authentication & Exports**: API-key RBAC is enforced (`AUTH_ENABLED=true`); OIDC/JWT user login and PDF report export are not implemented (JSON, Markdown, and CSV exports are supported).
- **Database Migrations**: SQL migrations in `infra/postgres/migrations/` run automatically via `docker-entrypoint-initdb.d` on fresh volumes; upgrading an existing persistent volume requires applying new migration files manually.

## Documentation

- [Domain Ubiquitous Language](UBIQUITOUS_LANGUAGE.md)
- [Product Requirements Document (PRD)](docs/PRD.md)
- [System Design Document (SDD)](docs/SYSTEM_DESIGN.md)
- [Database Design Reference](docs/DATABASE_DESIGN.md)
- [Architecture Decision Records (ADR)](docs/DECISIONS.md)
- [Benchmark Report](docs/BENCHMARK_REPORT.md)
- [PRD Status Report](docs/STATUS.md)

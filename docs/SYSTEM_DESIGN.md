# System Design Document (SDD) 

#### **Agent Evaluation-as-a-Service Platform** 

Engineering specification • Version 1.0 • 27 August 2026 

## **1. Architecture Overview** 

Recommended architecture: modular services around an asynchronous evaluation pipeline. Keep the control plane transactional and the trace/evaluation data plane analytical. 

Flow: Agent → OpenTelemetry Collector → Ingestion API → Queue → Trace Normalizer → ClickHouse/PostgreSQL → Evaluation Orchestrator → Evaluator Workers → Results Store → Regression Engine → REST API → Web Dashboard 

## **2. Logical Components** 

|Component|Responsibility|Suggested technology|
|---|---|---|
|OpenTelemetryCollector|Receive OTLP and batch/export|OTel Collector<br>|
|API Gateway|Auth,routing,rate limiting|Nginx/Traefk or cloud LB|
|Ingestion Service|Validate/enqueue trace batches|Python FastAPI or Node.js|
|Message Broker|Decouple ingestion/evaluation|Redis Streams initially;Kafka later|
|Trace Normalizer|Build canonical<br>sessions/trajectories<br>|Python|
|Metadata DB|Users, projects, datasets, confgs,<br>runs|PostgreSQL|
|Trace Store|Raw/normalized span analytics|ClickHouse|
|Object Store|Large artifacts/reports/raw<br>payload archives|S3-compatible storage|
|Evaluation Orchestrator|Partition runs, schedule jobs,<br>aggregate|Python worker service|
|Evaluator SDK|Plugin contract and built-ins|Pythonpackage|
|LLM Judge Adapter|Provider abstraction + structured<br>output|LiteLLM/OpenAI-compatible<br>adapter|
|Regression Engine|SPC and statistical comparisons|Python/scipy/statsmodels|
|REST API|Control/query plane|FastAPI|
|Dashboard|Visualization and drill-down|Next.js/React|
|Observability|Metrics/logs/traces|OpenTelemetry +<br>Prometheus/Grafana/Loki|



## **3. Deployment Topology** 

Local: Docker Compose with API, worker, PostgreSQL, ClickHouse, Redis, OTel Collector and frontend. Production: Kubernetes with separate deployments for API, workers, normalizer and scheduler; managed PostgreSQL/ClickHouse/object storage where available. 

## **4. Data Model** 

- Workspace(id, name, created_at) 

- Project(id, workspace_id, name, agent_name) 

- AgentVersion(id, project_id, version, commit_sha, model, prompt_hash, created_at) 

- Trace(trace_id, project_id, agent_version_id, start_time, end_time, status) 

- Span(span_id, trace_id, parent_span_id, kind, name, start_time, end_time, attributes, events) 

- Session(id, trace_id, case_id, trajectory_hash, normalized_status) 

- Dataset(id, project_id, name) 

- DatasetVersion(id, dataset_id, version, manifest_hash, created_at) 

- DatasetCase(id, dataset_version_id, case_id, input, expected_output, expected_trajectory, labels, metadata) 

- Evaluator(id, project_id, name) 

- EvaluatorVersion(id, evaluator_id, version, type, config, prompt_hash) 

- EvaluationRun(id, project_id, dataset_version_id, evaluator_config_hash, agent_version_id, baseline_run_id, status) 

- EvaluationResult(id, run_id, session_id, score, component_scores, evidence, judge_metadata) 

- RegressionEvent(id, run_id, metric, baseline_value, candidate_value, effect_size, confidence, rule, severity) 

## **5. Canonical Trace Representation** 

Normalize provider-specific span attributes into a canonical event model while preserving the original attributes. Suggested event fields: event_id, trace_id, span_id, parent_span_id, timestamp, event_type, actor, name, input_ref, output_ref, tool_name, arguments, result, error, latency_ms, tokens_in, tokens_out, cost, model, metadata. 

## **6. Trajectory Reconstruction** 

1. Group spans by trace_id and project. 

2. Construct the parent-child graph using span IDs. 

3. Sort siblings deterministically using start timestamp plus span ID as a tie-breaker. 

4. Map known span names/attributes into canonical event types. 

5. Preserve unknown spans as metadata rather than dropping them. 

6. Mark incomplete traces when parent/child links or required attributes are missing. 

7. Produce a trajectory hash for caching and reproducibility. 

## **7. Storage Strategy** 

|Data<br>|Store|Reason|
|---|---|---|
|Workspace/confgmetadata|PostgreSQL|Transactions,relationships,RBAC|
|Raw/normalized spans|ClickHouse|Columnar analytics and high-<br>volume fltering|
|Largeprompt/output artifacts|Object storage|Avoid oversized database rows|
|Run state|PostgreSQL +queue|Transactional lifecycle|
|Evaluation metrics|ClickHouse|Trend and aggregatequeries|
|Reports|Object storage + metadata<br>pointer|Downloadable immutable<br>artifacts|



## **8. Evaluation Execution** 

An evaluation run is immutable. The orchestrator snapshots dataset version, evaluator versions, agent version metadata and judge configuration. It creates one job per case/session, workers execute evaluators, and the aggregator writes final metrics only after all required jobs complete or are explicitly marked failed. 

## **9. Evaluator Contract** 

Conceptual interface: evaluate(session, reference, config) → EvaluationResult(score, status, evidence, metadata). EvaluationResult should contain evaluator_id/version, score in a documented range, pass/fail/unknown status, evidence pointers, latency, and error information. 

## **10. Trajectory Matching Design** 

|Mode|Use|
|---|---|
|Exact|Same event/tool sequence and normalized<br>arguments|
|Partial|Required events must appear in order; optional<br>events tolerated|
|Semantic|Tool/action names or arguments compared with<br>normalized semantic rules|
|Constraint|Validate invariants such as 'search before purchase'<br>or 'approval required'|



Do not use a single fuzzy similarity number as the trajectory metric. Return mismatch operations such as missing_event, unexpected_event, wrong_tool, wrong_order, invalid_arguments and extra_retries so engineers can debug failures. 

## **11. LLM-as-Judge Design** 

- Input only the minimum trace fields required by the rubric. 

- Use a versioned rubric with explicit scoring anchors. 

- Request JSON-schema-constrained output where provider supports it. 

- Validate judge output before accepting it. 

- Record model/provider/version, prompt hash, temperature and timestamp. 

- Support judge abstention on insufficient evidence. 

- Never let an LLM judge override deterministic safety/schema/tool validity gates unless explicitly configured. 

## **12. Regression Engine** 

Baseline and candidate runs are compared at metric, category and case level. Recommended detectors: mean/median delta with bootstrap confidence intervals; pass-rate comparison; EWMA/CUSUM for sequential monitoring; Shewhart-style control limits for stable aggregate metrics. The system should report both statistical and practical significance. 

## **13. API Design** 

|Method|Path|Notes|
|---|---|---|
|POST|/api/v1/traces/otlp|OTLP ingestion; idempotency key<br>recommended|
|GET|/api/v1/sessions/{id}|Trace + normalized trajectory|
|POST|/api/v1/datasets|Dataset metadata|
|POST|/api/v1/datasets/{id}/versions|Immutable version|
|POST|/api/v1/runs|Starts async run|
|GET|/api/v1/runs/{id}|Lifecycle + summary|
|GET|/api/v1/runs/{id}/results|Paginated results|
|POST|/api/v1/comparisons|Baseline/candidate analysis|
|GET|/api/v1/regressions|Regression events|
|GET|/api/v1/reports/{id}|Report metadata/download|



## **14. API Idempotency & Failure Handling** 

- Trace ingestion: use trace_id/span_id uniqueness plus batch idempotency. 

- Run creation: require client idempotency key. 

- Workers: jobs are retryable and result writes are upsert/idempotent. 

- Poison messages: dead-letter queue with error payload and retry count. 

- Partial traces: ingest with completeness status; evaluators can return unknown. 

- LLM provider outage: retry with bounded exponential backoff; do not silently switch judge models unless policy permits. 

- Evaluation cancellation: cooperative cancellation with terminal run state. 

## **15. Security** 

- JWT/OIDC authentication for users and service credentials for ingestion. 

- Workspace/project-level authorization on every resource query. 

- Encrypt data in transit and at rest. 

- Store LLM API keys in a secret manager; never in evaluator configs. 

- Redact or hash sensitive trace attributes before persistence where configured. 

- Audit dataset, evaluator, run and permission changes. 

- Apply retention policies to raw prompts/outputs because they may contain sensitive production data. 

## **16. Observability** 

- Platform traces use OpenTelemetry and include trace IDs linking API → queue → worker → evaluator. 

- Metrics: traces_ingested, ingestion_errors, queue_lag, evaluation_duration, evaluator_error_rate, judge_latency, regression_count. 

- Structured logs include workspace/project/run/session IDs. 

- Dashboard should expose pipeline health independently from agent quality. 

## **17. Performance & Scaling** 

- Scale API and workers independently. 

- Partition evaluation jobs by dataset case/session. 

- Use ClickHouse materialized views for common trend queries. 

- Cache immutable evaluation inputs/results using hashes. 

- Batch LLM judge requests only when provider semantics permit it. 

- Keep dashboard queries aggregate-first; fetch full traces only on drill-down. 

## **18. Testing Strategy** 

|Layer|Tests|
|---|---|
|Unit|Trajectory normalization, matching, scoring, SPC<br>calculations|
|Contract|OTLPpayloads,evaluator interface,API schemas|
|Integration|API + PostgreSQL + ClickHouse +queue|
|Golden|Known traces produce expected trajectory and<br>evaluator outcomes|
|Property|Ordering/idempotency/invariant tests for trace<br>reconstruction|
|Load|Trace ingestion throughput, ClickHouse query<br>latency,worker concurrency|
|Statistical validation|Seeded regressions and false-positive/negative<br>analysis|
|End-to-end|Agent emits trace → run → score → regression →<br>dashboard|



## **19. Suggested Repository Structure** 

agent-eval-platform/ 

- ├── apps/ │   ── api/├ │   ── worker/├ │   ── normalizer/├ │   ── scheduler/├ │   └── web/ ├── packages/ │   ── evaluator-sdk/├ │   ── trajectory/├ │   ── schemas/├ │   └── regression/ ├── infra/ │   ── docker/├ │   ── otel/├ │   └── migrations/ ├── benchmarks/ ├── docs/ ├── tests/ └── docker-compose.yml 

## **20. Recommended Build Order** 

8. Start with the canonical trace schema and one fixed benchmark corpus. 

9. Implement OTLP ingestion and deterministic session reconstruction. 

10. Build the trajectory viewer before sophisticated scoring; this exposes data-model flaws early. 

11. Implement exact/partial trajectory evaluators and golden dataset versioning. 

12. Add async evaluation runs and result aggregation. 

13. Add one LLM judge with strict structured output. 

14. Implement baseline/candidate comparison and seeded regression tests. 

15. Build the dashboard around the APIs rather than embedding business logic in the frontend. 

16. Add SPC methods only after deterministic metrics are stable. 

17. Finish with security, load testing, deployment and benchmark validation. 

## **21. Key Engineering Decisions** 

|Decision|Recommendation|Why|
|---|---|---|
|Primary backend language|Python|Strong evaluation/statistics<br>ecosystem and LLM tooling|
|API framework|FastAPI|Typed contracts and async-<br>friendlyAPI|
|Frontend|Next.js + React + TypeScript|Good dashboard ergonomics|
|Transactional DB|PostgreSQL|Reliable metadata/versioning|
|Analytical DB|ClickHouse|High-volume trace/metric<br>analytics|
|Queue|Redis Streams for MVP|Simple local deployment; migrate<br>to Kafka if needed|
|Trace standard|OpenTelemetry|Vendor-neutralproduction traces|
|Containerization|Docker|Reproducible local/prod<br>packaging|



## **22. Definition of Done** 

- A sample agent can emit OTLP traces into the platform. 

- A trace can be opened and its reconstructed trajectory is understandable. 

- A golden dataset can be versioned. 

- An evaluation run can be launched and reproduced. 

- At least one deterministic and one LLM judge score are visible. 

- A seeded regression is detected with evidence and statistical context. 

- A report links aggregate regression → affected cases → trace evidence. 

- The whole MVP starts with one documented command and has automated tests. 

## **23. Analysis Addendum — Recommended Additions (v1.1)** 

Companion additions to PRD section 19. These extend the architecture without changing the core pipeline (Ingestion -> Normalizer -> Store -> Orchestrator -> Evaluators -> Regression -> API -> Dashboard). 

**Reference Agent / Trace Generator —** New component. A small OTel-instrumented sample agent (Python, OpenAI or Anthropic SDK + a couple of stub tools) used to produce OTLP traces for local dev, the benchmark 

corpus, and demo/regression seeding. Lives at apps/reference-agent/ in the repo. Without it, ingestion and normalization cannot be exercised until a real production agent is wired in. 

**Notification Service —** New component. Subscribes to RegressionEvent writes and dispatches to configured Slack/webhook/email targets. Suggested technology: lightweight Python worker reusing the existing queue; no new infra required. 

**Prompt-Injection / Policy Evaluator —** New built-in deterministic evaluator alongside FR-06's family: scans tool call arguments/results and LLM outputs in a session for injection markers, disallowed tool invocations, or constraint violations defined in the dataset's `constraints` field. 

**New API endpoints —** POST /api/v1/alerts/webhooks (register a notification target); GET /api/v1/alerts (list dispatched alerts, for audit). 

**Local-first Trace Store option —** For Phase 1-2, offer DuckDB as an embedded, zero-ops alternative to ClickHouse behind the same storage interface. Same SQL-like analytical query surface, no separate service to run locally. Document ClickHouse as the migration target once trace volume or concurrent dashboard load requires it — the storage interface in section 7 should be written against an abstraction that supports both from day one. 

**Deployment topology note —** Recommend treating the Kubernetes topology (section 3) and RBAC (FR-13) as Phase 8 deliverables per the existing Recommended Build Order, so Phases 1-6 stay achievable on Docker Compose alone with API-key auth. 

## **24. Detailed Data & Repository Design (v1.2 Refinement)** 

This section refines section 4 (Data Model) and section 19 (Repository Structure) with a more concrete, buildable design. It supersedes the specific points noted below; everything else in the original sections still holds. 

### **24.1 Architecture confirmation** 

Build as a modular monolith plus asynchronous workers, not a microservices mesh. Clear internal package boundaries (evaluator-sdk, trajectory, regression, schemas) let pieces become standalone services later without a rewrite. This confirms the existing decision in section 21 and the Phase 1-6 scope-cut in section 23; no Kafka, Kubernetes, Temporal, or service-per-component split in v1. 

### **24.2 Refined repository structure** 

- apps/api — FastAPI app: api/v1 routers (auth, projects, agents, traces, datasets, evaluators, evaluation_runs, regressions, reports), core/ (config, security, db), models/, schemas/, services/, repositories/ 

- apps/worker — task modules: evaluation, trajectory, llm_judge, regression 

- apps/reference-agent — the instrumented demo agent from section 23, used for local dev, demo and benchmark generation 

- apps/web — Next.js dashboard, feature-folder per domain (dashboard, traces, datasets, evaluators, runs, regressions) 

- packages/trajectory, packages/evaluator-sdk (with evaluators/ subpackage per built-in evaluator), packages/regression, packages/schemas — unchanged from section 19, now with concrete internal module lists 

- infra/docker, infra/postgres/migrations, infra/clickhouse/migrations, infra/otel, infra/redis 

- benchmarks/{datasets,traces,expected,scripts} 

- scripts/{seed_db.py, ingest_trace.py, run_benchmark.py, generate_report.py} 

### **24.3 PostgreSQL domain schemas (refines section 4)** 

Organize PostgreSQL into named schemas instead of one flat namespace. Full table list: 

**identity —** users, workspace_members (role: OWNER/ADMIN/ENGINEER/VIEWER) 

**core —** workspaces, projects, agents, agent_versions 

**datasets —** datasets, dataset_versions, dataset_cases, dataset_case_steps (optional Phase 2+ decomposition of expected_trajectory into queryable rows) 

**evaluation —** evaluators, evaluator_versions, evaluation_runs, evaluation_run_evaluators (junction: run x evaluator_version, weight, is_required), evaluation_results, evaluation_evidence (typed evidence rows: evidence_type, span_id, field_path, expected_value, actual_value — the concrete implementation of section 10's structured mismatch operations) 

**regression —** regression_events, evaluation_reports (metadata + object-storage pointer, never the report body itself) 

**tracing —** traces (metadata only — trace_id, agent_version_id, span_count, is_complete), sessions (links trace to an optional dataset_case, trajectory_hash, status) 

### **24.4 Key changes versus the original section 4** 

- Project no longer carries a single agent_name field; Agent becomes its own entity so one project can hold multiple agents, each independently versioned. 

- EvaluationRun no longer carries a single evaluator_config_hash; evaluation_run_evaluators lets one run compose multiple evaluator versions with individual weights, matching the weighted-composition rule in section 10 of the PRD. 

- EvaluationResult.evidence becomes a proper evaluation_evidence table instead of a JSONB blob, so the dashboard's session explorer (section 13 of the PRD) can query 'show me every wrong_tool evidence row for this run' directly. 

- RegressionEvent and reports gain first-class tables (evaluation_reports) with an explicit object-storage pointer, consistent with the storage strategy in section 7. 

### **24.5 ID strategy** 

Use UUIDs for all internally-generated entities (project_id, dataset_id, run_id, session_id). Preserve 

OpenTelemetry trace_id/span_id in their native string form rather than converting them into internal UUIDs — keep an internal database id alongside the external OTel id, never replace one with the other. 

### **24.6 Indexing plan (minimum set)** 

- workspace_members: UNIQUE(workspace_id, user_id) 

- agent_versions: UNIQUE(agent_id, version) 

- dataset_versions: UNIQUE(dataset_id, version); dataset_cases: UNIQUE(dataset_version_id, case_key) 

- traces: UNIQUE(trace_id); INDEX(project_id, agent_version_id, start_time) 

- sessions: INDEX(project_id, agent_version_id, dataset_case_id, started_at) 

- evaluation_runs: INDEX(project_id, agent_version_id, dataset_version_id, created_at) 

- evaluation_results: INDEX(evaluation_run_id, session_id, evaluator_version_id) 

- regression_events: INDEX(evaluation_run_id, created_at) 

### **24.7 Phase-by-phase schema rollout (maps to section 20)** 

**Phase 1-2 (Foundation, Trace pipeline) —** projects, agents, agent_versions, traces, sessions only — get OTLP trace -> normalization -> session -> trajectory working before adding evaluation tables. 

**Phase 3 (Evaluation core) —** datasets, dataset_versions, dataset_cases (dataset_case_steps deferred unless the trajectory matcher needs row-level queries early). 

**Phase 4 (Judge & runs) —** evaluators, evaluator_versions, evaluation_runs, evaluation_run_evaluators, evaluation_results, evaluation_evidence. 

**Phase 5 (Regression) —** regression_events, evaluation_reports. 

### **24.8 Note on Trace Store default (updates section 23)** 

Section 23 suggested DuckDB as the default local Trace Store to reduce Docker Compose weight. On review, keep ClickHouse as the default from Phase 1 as originally specified in section 2 and 3 — Docker Compose already provisions it, span data is analytical by nature from day one, and splitting the storage interface into 'local mode' and 'real mode' adds its own maintenance cost. Treat DuckDB only as a documented fallback if ClickHouse setup becomes a measured blocker during Phase 1, not the default path. 


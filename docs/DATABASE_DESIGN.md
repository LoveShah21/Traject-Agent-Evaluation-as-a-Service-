# Traject — Normalized Database Design

Companion reference to System Design §24. This is the buildable DDL-level version of that
section — give this file to the coding agent alongside `PRD.md` and `SYSTEM_DESIGN.md` so it
has the exact tables, types, and constraints instead of re-deriving them.

Two stores, one job each:

- **PostgreSQL** — control-plane data: identity, config, versions, results, lineage. Source of
  truth. Highly normalized.
- **ClickHouse** — data-plane data: raw spans/events at trace volume. Analytically optimized,
  intentionally *not* normalized.

Never put spans in Postgres and never make ClickHouse the source of truth for anything
transactional. If a query needs a JOIN across many small rows with strong consistency, it's a
Postgres table. If a query is an aggregate over millions of rows, it's a ClickHouse table.

---

## 0. Schema map

```
PostgreSQL
├── identity     users, workspace_members
├── core         workspaces, projects, agents, agent_versions
├── datasets     datasets, dataset_versions, dataset_cases, dataset_case_steps
├── evaluation   evaluators, evaluator_versions, evaluation_runs,
│                evaluation_run_evaluators, evaluation_results, evaluation_evidence
├── regression   regression_events, evaluation_reports
└── tracing      traces, sessions

ClickHouse
└── spans

Object storage (S3/MinIO)
└── reports/run_<id>/{report.json, report.csv, report.pdf}
```

Build order (mirrors System Design §24.7 — do not create tables ahead of the phase that needs
them):

| Phase | Schemas / tables introduced |
|---|---|
| 1–2 (Foundation, Trace pipeline) | `core.*` (minus nothing), `tracing.*` |
| 3 (Evaluation core) | `datasets.*` (defer `dataset_case_steps` if not needed yet) |
| 4 (Judge & runs) | `evaluation.*` |
| 5 (Regression) | `regression.*` |
| 8 (Hardening) | `identity.*` (RBAC becomes load-bearing here, though the tables can exist earlier as single-user stubs) |

---

## 1. `identity` schema

### `identity.users`

```sql
CREATE TABLE identity.users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email           VARCHAR(320) NOT NULL UNIQUE,
    name            VARCHAR(200) NOT NULL,
    password_hash   VARCHAR(255),          -- NULL if auth is via OIDC/SSO only
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

### `identity.workspace_members`

```sql
CREATE TYPE identity.workspace_role AS ENUM ('OWNER', 'ADMIN', 'ENGINEER', 'VIEWER');

CREATE TABLE identity.workspace_members (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    UUID NOT NULL REFERENCES core.workspaces(id) ON DELETE CASCADE,
    user_id         UUID NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
    role            identity.workspace_role NOT NULL DEFAULT 'VIEWER',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, user_id)
);

CREATE INDEX idx_workspace_members_user ON identity.workspace_members(user_id);
```

MVP note: for Phases 1–7, a single default workspace with one OWNER row is enough. Don't build
an invite/SSO flow until Phase 8.

---

## 2. `core` schema

### `core.workspaces`

```sql
CREATE TABLE core.workspaces (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            VARCHAR(200) NOT NULL,
    slug            VARCHAR(100) NOT NULL UNIQUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

### `core.projects`

```sql
CREATE TABLE core.projects (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    UUID NOT NULL REFERENCES core.workspaces(id) ON DELETE CASCADE,
    name            VARCHAR(200) NOT NULL,
    slug            VARCHAR(100) NOT NULL,
    description     TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, slug)
);

CREATE INDEX idx_projects_workspace ON core.projects(workspace_id);
```

### `core.agents`

A project can contain more than one agent (e.g. a router agent and a sub-agent evaluated
separately). This is the fix versus the original flat `project.agent_name` field.

```sql
CREATE TABLE core.agents (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    name            VARCHAR(200) NOT NULL,
    description     TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, name)
);

CREATE INDEX idx_agents_project ON core.agents(project_id);
```

### `core.agent_versions`

The pivot that makes "did v2.4.1 regress vs v2.3.8" answerable. Never overwrite the current
version in place — always insert a new row.

```sql
CREATE TABLE core.agent_versions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    agent_id        UUID NOT NULL REFERENCES core.agents(id) ON DELETE CASCADE,
    version         VARCHAR(50) NOT NULL,       -- e.g. "v2.4.1", semver or freeform
    commit_sha      VARCHAR(40),
    model_provider  VARCHAR(50),                -- "openai", "anthropic", etc.
    model_name      VARCHAR(100),
    prompt_hash     VARCHAR(64),                -- sha256 of the system prompt used
    config_hash     VARCHAR(64),                -- sha256 of the full agent config
    metadata        JSONB NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (agent_id, version)
);

CREATE INDEX idx_agent_versions_agent ON core.agent_versions(agent_id);
```

---

## 3. `datasets` schema

Golden datasets are immutable once referenced by any evaluation run — never mutate a
`dataset_version` in place; publish a new version instead.

### `datasets.datasets`

```sql
CREATE TABLE datasets.datasets (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    name            VARCHAR(200) NOT NULL,
    description     TEXT,
    created_by      UUID REFERENCES identity.users(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, name)
);
```

### `datasets.dataset_versions`

```sql
CREATE TABLE datasets.dataset_versions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_id      UUID NOT NULL REFERENCES datasets.datasets(id) ON DELETE CASCADE,
    version         INTEGER NOT NULL,
    description     TEXT,
    manifest_hash   VARCHAR(64) NOT NULL,   -- sha256 over all cases in this version, for integrity checks
    created_by      UUID REFERENCES identity.users(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (dataset_id, version)
);

CREATE INDEX idx_dataset_versions_dataset ON datasets.dataset_versions(dataset_id);
```

### `datasets.dataset_cases`

One row per evaluation scenario ("golden case").

```sql
CREATE TABLE datasets.dataset_cases (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_version_id     UUID NOT NULL REFERENCES datasets.dataset_versions(id) ON DELETE CASCADE,
    case_key               VARCHAR(200) NOT NULL,   -- human-readable stable key, e.g. "booking_001"
    input                  TEXT NOT NULL,
    expected_output        TEXT,
    expected_trajectory    JSONB,                    -- ordered list of {tool, arguments?} — see note below
    constraints            JSONB NOT NULL DEFAULT '{}', -- policy/safety constraints checked by FR-17's evaluator
    metadata               JSONB NOT NULL DEFAULT '{}',
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (dataset_version_id, case_key)
);

CREATE INDEX idx_dataset_cases_version ON datasets.dataset_cases(dataset_version_id);
```

`expected_trajectory` example:

```json
[
  { "tool": "search_flights" },
  { "tool": "select_flight" },
  { "tool": "book_flight" }
]
```

### `datasets.dataset_case_steps` (optional — Phase 2+ enhancement)

Decomposes `expected_trajectory` into queryable rows. Only build this once the trajectory
matcher needs row-level SQL queries (e.g. "which cases expect `book_flight` as step 3");
until then, the JSONB column above is sufficient and cheaper to build.

```sql
CREATE TABLE datasets.dataset_case_steps (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_case_id     UUID NOT NULL REFERENCES datasets.dataset_cases(id) ON DELETE CASCADE,
    step_order          INTEGER NOT NULL,
    event_type          VARCHAR(50) NOT NULL,     -- "TOOL_CALL", "LLM_CALL", "RETRIEVAL", etc.
    tool_name           VARCHAR(200),
    expected_arguments  JSONB,
    constraints         JSONB NOT NULL DEFAULT '{}',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (dataset_case_id, step_order)
);

CREATE INDEX idx_dataset_case_steps_case ON datasets.dataset_case_steps(dataset_case_id);
```

---

## 4. `evaluation` schema

### `evaluation.evaluators`

```sql
CREATE TYPE evaluation.evaluator_type AS ENUM ('DETERMINISTIC', 'LLM_JUDGE', 'COMPOSITE');

CREATE TABLE evaluation.evaluators (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    name            VARCHAR(200) NOT NULL,
    description     TEXT,
    evaluator_type  evaluation.evaluator_type NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, name)
);
```

### `evaluation.evaluator_versions`

```sql
CREATE TABLE evaluation.evaluator_versions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    evaluator_id        UUID NOT NULL REFERENCES evaluation.evaluators(id) ON DELETE CASCADE,
    version             INTEGER NOT NULL,
    config              JSONB NOT NULL DEFAULT '{}',   -- e.g. {"score_range":[0,1],"rubric":{...}}
    prompt_template     TEXT,                          -- only for LLM_JUDGE type
    model_provider      VARCHAR(50),
    model_name          VARCHAR(100),
    temperature         DECIMAL(3,2),
    config_hash         VARCHAR(64) NOT NULL,
    created_by          UUID REFERENCES identity.users(id),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (evaluator_id, version)
);

CREATE INDEX idx_evaluator_versions_evaluator ON evaluation.evaluator_versions(evaluator_id);
```

### `evaluation.evaluation_runs`

```sql
CREATE TYPE evaluation.run_status AS ENUM ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED');
CREATE TYPE evaluation.run_type   AS ENUM ('BASELINE', 'CANDIDATE', 'PRODUCTION', 'BENCHMARK');

CREATE TABLE evaluation.evaluation_runs (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id              UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    agent_version_id        UUID NOT NULL REFERENCES core.agent_versions(id),
    dataset_version_id      UUID REFERENCES datasets.dataset_versions(id),  -- NULL for pure production monitoring runs
    status                  evaluation.run_status NOT NULL DEFAULT 'PENDING',
    run_type                evaluation.run_type NOT NULL,
    baseline_run_id         UUID REFERENCES evaluation.evaluation_runs(id), -- self-reference for comparison
    started_at              TIMESTAMPTZ,
    completed_at            TIMESTAMPTZ,
    created_by              UUID REFERENCES identity.users(id),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_eval_runs_project     ON evaluation.evaluation_runs(project_id);
CREATE INDEX idx_eval_runs_agent_ver   ON evaluation.evaluation_runs(agent_version_id);
CREATE INDEX idx_eval_runs_dataset_ver ON evaluation.evaluation_runs(dataset_version_id);
CREATE INDEX idx_eval_runs_created     ON evaluation.evaluation_runs(created_at);
```

### `evaluation.evaluation_run_evaluators`

Junction table — a run composes multiple evaluator versions, each with its own weight. This
replaces a single `evaluator_config_hash` column and is what makes the weighted composite score
in PRD §8 implementable.

```sql
CREATE TABLE evaluation.evaluation_run_evaluators (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    evaluation_run_id       UUID NOT NULL REFERENCES evaluation.evaluation_runs(id) ON DELETE CASCADE,
    evaluator_version_id    UUID NOT NULL REFERENCES evaluation.evaluator_versions(id),
    weight                  DECIMAL(4,3) NOT NULL DEFAULT 1.0,
    is_required             BOOLEAN NOT NULL DEFAULT FALSE, -- if TRUE, failing this evaluator fails the case regardless of composite score
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (evaluation_run_id, evaluator_version_id)
);
```

### `evaluation.evaluation_results`

One row per (run, session, evaluator) triple. Deliberately generic — do not add
`trajectory_score`, `llm_score`, etc. as separate columns; new evaluators must not require a
migration.

```sql
CREATE TYPE evaluation.result_status AS ENUM ('PASSED', 'FAILED', 'ERROR', 'SKIPPED');

CREATE TABLE evaluation.evaluation_results (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    evaluation_run_id       UUID NOT NULL REFERENCES evaluation.evaluation_runs(id) ON DELETE CASCADE,
    session_id              UUID NOT NULL REFERENCES tracing.sessions(id) ON DELETE CASCADE,
    evaluator_version_id    UUID NOT NULL REFERENCES evaluation.evaluator_versions(id),
    score                   DECIMAL(5,4),          -- normalized 0-1; NULL if status is ERROR/SKIPPED
    status                  evaluation.result_status NOT NULL,
    duration_ms             INTEGER,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (evaluation_run_id, session_id, evaluator_version_id)
);

CREATE INDEX idx_eval_results_run       ON evaluation.evaluation_results(evaluation_run_id);
CREATE INDEX idx_eval_results_session   ON evaluation.evaluation_results(session_id);
CREATE INDEX idx_eval_results_evaluator ON evaluation.evaluation_results(evaluator_version_id);
```

### `evaluation.evaluation_evidence`

The structured "why" behind a score — the concrete implementation of System Design §10's
mismatch operations (`wrong_tool`, `missing_event`, `wrong_order`, etc.).

```sql
CREATE TABLE evaluation.evaluation_evidence (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    evaluation_result_id    UUID NOT NULL REFERENCES evaluation.evaluation_results(id) ON DELETE CASCADE,
    evidence_type           VARCHAR(50) NOT NULL,   -- "wrong_tool", "missing_event", "wrong_order",
                                                     -- "invalid_arguments", "constraint_violation", etc.
    span_id                 VARCHAR(64),            -- native OTel span id this evidence points to, if any
    field_path              VARCHAR(255),           -- e.g. "trajectory[2].tool"
    expected_value          JSONB,
    actual_value            JSONB,
    message                 TEXT NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_evidence_result ON evaluation.evaluation_evidence(evaluation_result_id);
CREATE INDEX idx_evidence_type   ON evaluation.evaluation_evidence(evidence_type);
```

---

## 5. `regression` schema

### `regression.regression_events`

```sql
CREATE TYPE regression.severity AS ENUM ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL');

CREATE TABLE regression.regression_events (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    evaluation_run_id   UUID NOT NULL REFERENCES evaluation.evaluation_runs(id) ON DELETE CASCADE,
    metric_name         VARCHAR(100) NOT NULL,       -- e.g. "trajectory_score"
    severity            regression.severity NOT NULL,
    baseline_value      DECIMAL(10,4),
    candidate_value     DECIMAL(10,4),
    absolute_delta      DECIMAL(10,4),
    relative_delta      DECIMAL(10,4),
    effect_size         DECIMAL(10,4),
    p_value             DECIMAL(10,6),
    confidence_lower    DECIMAL(10,4),
    confidence_upper    DECIMAL(10,4),
    detection_method    VARCHAR(50) NOT NULL,        -- "CUSUM", "threshold", "welch_t_test", etc.
    message             TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_regression_events_run     ON regression.regression_events(evaluation_run_id);
CREATE INDEX idx_regression_events_created ON regression.regression_events(created_at);
```

### `regression.evaluation_reports`

Pointer only — never store the report body in Postgres.

```sql
CREATE TABLE regression.evaluation_reports (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    evaluation_run_id   UUID NOT NULL REFERENCES evaluation.evaluation_runs(id) ON DELETE CASCADE,
    report_type         VARCHAR(50) NOT NULL,   -- "regression_summary", "benchmark_export", etc.
    storage_key         VARCHAR(500) NOT NULL,  -- e.g. "reports/run_<id>/report.json"
    format               VARCHAR(20) NOT NULL,   -- "json", "csv", "pdf"
    generated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_reports_run ON regression.evaluation_reports(evaluation_run_id);
```

### `regression.alert_webhooks` (from PRD §19 FR-16)

```sql
CREATE TYPE regression.webhook_kind AS ENUM ('SLACK', 'GENERIC', 'EMAIL');

CREATE TABLE regression.alert_webhooks (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    kind            regression.webhook_kind NOT NULL,
    target_url      TEXT NOT NULL,          -- webhook URL, or mailto address for EMAIL
    min_severity    regression.severity NOT NULL DEFAULT 'MEDIUM',
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE regression.alert_dispatches (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    regression_event_id     UUID NOT NULL REFERENCES regression.regression_events(id) ON DELETE CASCADE,
    alert_webhook_id        UUID NOT NULL REFERENCES regression.alert_webhooks(id) ON DELETE CASCADE,
    status                  VARCHAR(20) NOT NULL,  -- "SENT", "FAILED"
    response_code           INTEGER,
    dispatched_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_dispatches_event ON regression.alert_dispatches(regression_event_id);
```

---

## 6. `tracing` schema

### `tracing.traces`

Metadata only. Do **not** put spans here — see the ClickHouse section below.

```sql
CREATE TABLE tracing.traces (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    trace_id            VARCHAR(64) NOT NULL UNIQUE,   -- native OTel trace id, kept as string
    project_id          UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    agent_version_id    UUID REFERENCES core.agent_versions(id),
    session_id          UUID,                          -- backfilled once session reconstruction runs
    start_time          TIMESTAMPTZ,
    end_time            TIMESTAMPTZ,
    status              VARCHAR(20) NOT NULL DEFAULT 'INGESTED', -- "INGESTED","NORMALIZED","ERROR"
    span_count          INTEGER NOT NULL DEFAULT 0,
    is_complete         BOOLEAN NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_traces_project    ON tracing.traces(project_id);
CREATE INDEX idx_traces_agent_ver  ON tracing.traces(agent_version_id);
CREATE INDEX idx_traces_start_time ON tracing.traces(start_time);
```

### `tracing.sessions`

The evaluation unit — links a trace to an optional golden case.

```sql
CREATE TYPE tracing.session_status AS ENUM ('PENDING', 'READY', 'ERROR');

CREATE TABLE tracing.sessions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id          UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    trace_id            VARCHAR(64) NOT NULL REFERENCES tracing.traces(trace_id),
    dataset_case_id     UUID REFERENCES datasets.dataset_cases(id),  -- NULL for pure production sessions
    agent_version_id    UUID NOT NULL REFERENCES core.agent_versions(id),
    trajectory_hash     VARCHAR(64),   -- sha256 of the normalized tool-call sequence, for fast dedup/compare
    status              tracing.session_status NOT NULL DEFAULT 'PENDING',
    started_at          TIMESTAMPTZ,
    ended_at            TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_sessions_project      ON tracing.sessions(project_id);
CREATE INDEX idx_sessions_agent_ver    ON tracing.sessions(agent_version_id);
CREATE INDEX idx_sessions_dataset_case ON tracing.sessions(dataset_case_id);
CREATE INDEX idx_sessions_started      ON tracing.sessions(started_at);
```

> Add the deferred FK now that `sessions` exists:
> `ALTER TABLE tracing.traces ADD CONSTRAINT fk_traces_session FOREIGN KEY (session_id) REFERENCES tracing.sessions(id);`

---

## 7. ClickHouse: `spans`

Analytically optimized, denormalized by design. One row per span/event.

```sql
CREATE TABLE spans
(
    timestamp             DateTime64(3),
    trace_id              String,
    span_id               String,
    parent_span_id        String,
    project_id            UUID,
    agent_version_id      UUID,

    span_name             String,
    span_kind             LowCardinality(String),   -- "INTERNAL","CLIENT","SERVER", etc.
    event_type            LowCardinality(String),   -- "LLM_CALL","TOOL_CALL","RETRIEVAL","ERROR"

    start_time            DateTime64(3),
    end_time              DateTime64(3),
    duration_ms           UInt32,

    model_provider        LowCardinality(String),
    model_name             LowCardinality(String),

    tool_name              String,
    tool_arguments         String,   -- JSON-encoded string; parse at query/application time
    tool_result            String,   -- JSON-encoded string

    input_tokens           UInt32,
    output_tokens          UInt32,
    total_tokens            UInt32,
    estimated_cost          Float64,

    status                  LowCardinality(String),  -- "OK","ERROR"
    error_type              String,
    error_message           String,

    attributes              String,   -- JSON-encoded string of remaining OTel span attributes
    events                  String,   -- JSON-encoded array of span events
    resource_attributes     String    -- JSON-encoded string of OTel resource attributes
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(timestamp)
ORDER BY (project_id, agent_version_id, trace_id, timestamp)
TTL timestamp + INTERVAL 90 DAY DELETE;   -- adjust per PRD §19's per-workspace retention config
```

Notes:
- `trace_id` / `span_id` are kept as `String` (native OTel form), matching `tracing.traces.trace_id` in Postgres — join across stores by this string, never by an internal UUID.
- Prefer `JSON`/`Map(String,String)` ClickHouse types over string-encoded JSON if your ClickHouse version supports it well; the string-encoded form above is the safe baseline for early phases.
- `ORDER BY` doubles as the primary sort/index key in ClickHouse — this ordering is chosen for the two most common query shapes: "all spans for a project+agent-version over time" and "all spans for one trace."

---

## 8. Cross-store consistency rules

1. **Postgres is the source of truth for anything an evaluation decision depends on** (versions, scores, evidence, regression events). ClickHouse is a queryable cache of raw observability data — it can be rebuilt from raw OTLP if lost; Postgres cannot.
2. **Never join live across stores in a hot request path.** Fetch `tracing.sessions`/`tracing.traces` metadata from Postgres first, then query ClickHouse spans by the resolved `trace_id`.
3. **IDs**: internal UUID for everything Traject generates; native OTel string ID for anything OTel generates. Never convert one into the other in either direction.
4. **Immutability**: `dataset_versions`, `evaluator_versions`, and `agent_versions` rows are never updated after creation — publish a new version row instead. This is what makes `evaluation_runs` reproducible and audit-safe (PRD FR-14).

---

## 9. End-to-end lineage (for the agent's mental model)

```
agent_versions
      │
      ▼
traces (Postgres metadata) ──► spans (ClickHouse)
      │
      ▼
sessions ──optional──► dataset_cases (dataset_version)
      │
      ▼
evaluation_runs ──► evaluation_run_evaluators ──► evaluator_versions
      │
      ▼
evaluation_results ──► evaluation_evidence
      │
      ▼
regression_events ──► alert_dispatches ──► alert_webhooks
      │
      ▼
evaluation_reports (pointer into object storage)
```

Every arrow above must be traceable by a foreign key or an indexed lookup — if the agent ever
finds itself needing a table scan to answer "why did this run regress," a table or index is
missing from this design.
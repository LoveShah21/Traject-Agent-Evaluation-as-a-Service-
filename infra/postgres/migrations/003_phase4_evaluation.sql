-- Migration 003: Phase 4 Schemas (Evaluators, Evaluation Runs, Results, Evidence)
-- Exact DDL from DATABASE_DESIGN.md §4

CREATE TABLE IF NOT EXISTS evaluation.evaluators (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    name            VARCHAR(200) NOT NULL,
    description     TEXT,
    evaluator_type  VARCHAR(50) NOT NULL,    -- 'TRAJECTORY', 'LLM_JUDGE', 'CODE', 'COMPOSITE', 'BUILTIN'
    is_builtin      BOOLEAN NOT NULL DEFAULT false,
    created_by      UUID REFERENCES identity.users(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, name)
);

CREATE TABLE IF NOT EXISTS evaluation.evaluator_versions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    evaluator_id        UUID NOT NULL REFERENCES evaluation.evaluators(id) ON DELETE CASCADE,
    version             INTEGER NOT NULL,
    code_ref            TEXT,                   -- git ref or module path
    config              JSONB NOT NULL DEFAULT '{}',
    prompt_template     TEXT,                   -- for LLM-as-a-judge
    rubric              JSONB,                  -- grading rubric
    model_provider      VARCHAR(50),
    model_name          VARCHAR(100),
    created_by          UUID REFERENCES identity.users(id),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (evaluator_id, version)
);

CREATE INDEX IF NOT EXISTS idx_evaluator_versions_eval ON evaluation.evaluator_versions(evaluator_id);

CREATE TABLE IF NOT EXISTS evaluation.evaluation_runs (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id          UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    dataset_version_id  UUID NOT NULL REFERENCES datasets.dataset_versions(id),
    agent_version_id    UUID NOT NULL REFERENCES core.agent_versions(id),
    name                VARCHAR(200),
    trigger             VARCHAR(50) NOT NULL DEFAULT 'MANUAL',  -- 'MANUAL', 'CI_CD', 'SCHEDULED', 'STREAM'
    status              VARCHAR(50) NOT NULL DEFAULT 'PENDING',  -- 'PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELLED'
    overall_score       NUMERIC(5,4),                           -- composite score across all evaluators
    is_regression       BOOLEAN NOT NULL DEFAULT false,
    started_at          TIMESTAMPTZ,
    completed_at        TIMESTAMPTZ,
    created_by          UUID REFERENCES identity.users(id),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_eval_runs_project ON evaluation.evaluation_runs(project_id);
CREATE INDEX IF NOT EXISTS idx_eval_runs_agent ON evaluation.evaluation_runs(agent_version_id);
CREATE INDEX IF NOT EXISTS idx_eval_runs_dataset ON evaluation.evaluation_runs(dataset_version_id);

CREATE TABLE IF NOT EXISTS evaluation.evaluation_run_evaluators (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    evaluation_run_id       UUID NOT NULL REFERENCES evaluation.evaluation_runs(id) ON DELETE CASCADE,
    evaluator_version_id    UUID NOT NULL REFERENCES evaluation.evaluator_versions(id),
    weight                  NUMERIC(4,3) NOT NULL DEFAULT 1.000,
    UNIQUE (evaluation_run_id, evaluator_version_id)
);

CREATE TABLE IF NOT EXISTS evaluation.evaluation_results (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    evaluation_run_id       UUID NOT NULL REFERENCES evaluation.evaluation_runs(id) ON DELETE CASCADE,
    session_id              UUID NOT NULL REFERENCES tracing.sessions(id),
    evaluator_version_id    UUID NOT NULL REFERENCES evaluation.evaluator_versions(id),
    dataset_case_id         UUID REFERENCES datasets.dataset_cases(id),
    score                   NUMERIC(5,4) NOT NULL,
    status                  VARCHAR(50) NOT NULL,    -- 'PASSED', 'FAILED', 'ERROR', 'SKIPPED'
    duration_ms             INTEGER NOT NULL DEFAULT 0,
    metadata                JSONB NOT NULL DEFAULT '{}',
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_eval_results_run ON evaluation.evaluation_results(evaluation_run_id);
CREATE INDEX IF NOT EXISTS idx_eval_results_session ON evaluation.evaluation_results(session_id);
CREATE INDEX IF NOT EXISTS idx_eval_results_case ON evaluation.evaluation_results(dataset_case_id);

CREATE TABLE IF NOT EXISTS evaluation.evaluation_evidence (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    evaluation_result_id    UUID NOT NULL REFERENCES evaluation.evaluation_results(id) ON DELETE CASCADE,
    evidence_type           VARCHAR(50) NOT NULL,
    span_id                 VARCHAR(64),
    field_path              TEXT,
    expected_value          JSONB,
    actual_value            JSONB,
    message                 TEXT NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_eval_evidence_result ON evaluation.evaluation_evidence(evaluation_result_id);

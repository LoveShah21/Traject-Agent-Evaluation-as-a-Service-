-- Migration 004: Phase 5 Schemas (Regression Events, Evaluation Reports)
-- Exact DDL from DATABASE_DESIGN.md §5

CREATE TABLE IF NOT EXISTS regression.regression_events (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id              UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    evaluation_run_id       UUID NOT NULL REFERENCES evaluation.evaluation_runs(id) ON DELETE CASCADE,
    baseline_run_id         UUID REFERENCES evaluation.evaluation_runs(id),
    evaluator_id            UUID REFERENCES evaluation.evaluators(id),
    regression_type         VARCHAR(50) NOT NULL,   -- 'SCORE_DROP', 'NEW_FAILURES', 'TRAJECTORY_DRIFT', 'COST_SPIKE', 'LATENCY_SPIKE'
    severity                VARCHAR(20) NOT NULL,   -- 'CRITICAL', 'WARNING', 'INFO'
    baseline_score          NUMERIC(5,4),
    current_score           NUMERIC(5,4),
    score_delta             NUMERIC(5,4),
    root_cause_analysis     JSONB,
    acknowledged            BOOLEAN NOT NULL DEFAULT false,
    acknowledged_by         UUID REFERENCES identity.users(id),
    acknowledged_at         TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_reg_events_project ON regression.regression_events(project_id);
CREATE INDEX IF NOT EXISTS idx_reg_events_run ON regression.regression_events(evaluation_run_id);
CREATE INDEX IF NOT EXISTS idx_reg_events_severity ON regression.regression_events(severity);

CREATE TABLE IF NOT EXISTS regression.evaluation_reports (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    evaluation_run_id   UUID NOT NULL UNIQUE REFERENCES evaluation.evaluation_runs(id) ON DELETE CASCADE,
    summary             JSONB NOT NULL DEFAULT '{}',
    report_markdown     TEXT,
    generated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_eval_reports_run ON regression.evaluation_reports(evaluation_run_id);

-- Migration 005: Phase 6 Hardening — FR-16 Notifications + Schema Divergence Fixes
-- Fixes critical gaps identified in audit against DATABASE_DESIGN.md

-- ─────────────────────────────────────────────────────────────────────────────
-- 1. FR-16: regression.alert_webhooks + alert_dispatches (DATABASE_DESIGN.md §5)
-- ─────────────────────────────────────────────────────────────────────────────

DO $$ BEGIN
    CREATE TYPE regression.webhook_kind AS ENUM ('SLACK', 'GENERIC', 'EMAIL');
EXCEPTION
    WHEN duplicate_object THEN null;
END $$;

DO $$ BEGIN
    CREATE TYPE regression.severity AS ENUM ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL');
EXCEPTION
    WHEN duplicate_object THEN null;
END $$;

CREATE TABLE IF NOT EXISTS regression.alert_webhooks (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    kind            regression.webhook_kind NOT NULL,
    target_url      TEXT NOT NULL,          -- webhook URL, or mailto address for EMAIL
    min_severity    regression.severity NOT NULL DEFAULT 'MEDIUM',
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_alert_webhooks_project ON regression.alert_webhooks(project_id);

CREATE TABLE IF NOT EXISTS regression.alert_dispatches (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    regression_event_id     UUID NOT NULL REFERENCES regression.regression_events(id) ON DELETE CASCADE,
    alert_webhook_id        UUID NOT NULL REFERENCES regression.alert_webhooks(id) ON DELETE CASCADE,
    status                  VARCHAR(20) NOT NULL,  -- 'SENT', 'FAILED'
    response_code           INTEGER,
    dispatched_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_dispatches_event   ON regression.alert_dispatches(regression_event_id);
CREATE INDEX IF NOT EXISTS idx_dispatches_webhook ON regression.alert_dispatches(alert_webhook_id);

-- ─────────────────────────────────────────────────────────────────────────────
-- 2. regression.regression_events — add columns missing from DATABASE_DESIGN.md §5
-- ─────────────────────────────────────────────────────────────────────────────

ALTER TABLE regression.regression_events
    ADD COLUMN IF NOT EXISTS metric_name        VARCHAR(100),
    ADD COLUMN IF NOT EXISTS absolute_delta     DECIMAL(10,4),
    ADD COLUMN IF NOT EXISTS relative_delta     DECIMAL(10,4),
    ADD COLUMN IF NOT EXISTS effect_size        DECIMAL(10,4),
    ADD COLUMN IF NOT EXISTS p_value            DECIMAL(10,6),
    ADD COLUMN IF NOT EXISTS confidence_lower   DECIMAL(10,4),
    ADD COLUMN IF NOT EXISTS confidence_upper   DECIMAL(10,4),
    ADD COLUMN IF NOT EXISTS detection_method   VARCHAR(50),
    ADD COLUMN IF NOT EXISTS message            TEXT;

-- ─────────────────────────────────────────────────────────────────────────────
-- 3. regression.evaluation_reports — add pointer columns from DATABASE_DESIGN.md §5
-- ─────────────────────────────────────────────────────────────────────────────

ALTER TABLE regression.evaluation_reports
    ADD COLUMN IF NOT EXISTS report_type   VARCHAR(50),
    ADD COLUMN IF NOT EXISTS storage_key   VARCHAR(500),
    ADD COLUMN IF NOT EXISTS format        VARCHAR(20);

-- ─────────────────────────────────────────────────────────────────────────────
-- 4. evaluation.evaluator_versions — add missing columns from DATABASE_DESIGN.md §4
-- ─────────────────────────────────────────────────────────────────────────────

ALTER TABLE evaluation.evaluator_versions
    ADD COLUMN IF NOT EXISTS temperature    DECIMAL(3,2),
    ADD COLUMN IF NOT EXISTS config_hash    VARCHAR(64),
    ADD COLUMN IF NOT EXISTS rubric         JSONB;

-- ─────────────────────────────────────────────────────────────────────────────
-- 5. evaluation.evaluation_runs — add missing columns from DATABASE_DESIGN.md §4
-- ─────────────────────────────────────────────────────────────────────────────

DO $$ BEGIN
    CREATE TYPE evaluation.run_type AS ENUM ('BASELINE', 'CANDIDATE', 'PRODUCTION', 'BENCHMARK');
EXCEPTION
    WHEN duplicate_object THEN null;
END $$;

ALTER TABLE evaluation.evaluation_runs
    ADD COLUMN IF NOT EXISTS run_type           evaluation.run_type,
    ADD COLUMN IF NOT EXISTS baseline_run_id    UUID REFERENCES evaluation.evaluation_runs(id);

-- ─────────────────────────────────────────────────────────────────────────────
-- 6. evaluation.evaluation_results — add missing UNIQUE constraint
-- ─────────────────────────────────────────────────────────────────────────────

DO $$ BEGIN
    ALTER TABLE evaluation.evaluation_results
        ADD CONSTRAINT uq_eval_results_run_session_evaluator
        UNIQUE (evaluation_run_id, session_id, evaluator_version_id);
EXCEPTION
    WHEN duplicate_table THEN null;
    WHEN duplicate_object THEN null;
END $$;

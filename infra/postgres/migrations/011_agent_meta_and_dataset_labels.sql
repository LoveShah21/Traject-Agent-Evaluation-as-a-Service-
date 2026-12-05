-- Migration 011: Agent version tool/retrieval metadata for RCA and human labels on dataset cases
ALTER TABLE core.agent_versions
    ADD COLUMN IF NOT EXISTS tool_schema_hash VARCHAR(64),
    ADD COLUMN IF NOT EXISTS retrieval_corpus_version VARCHAR(100);

ALTER TABLE datasets.dataset_cases
    ADD COLUMN IF NOT EXISTS labels JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS annotator_metadata JSONB NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE evaluation.evaluation_runs
    ADD COLUMN IF NOT EXISTS summary JSONB NOT NULL DEFAULT '{}'::jsonb;

CREATE TABLE IF NOT EXISTS evaluation.evaluation_schedules (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id          UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    dataset_version_id  UUID NOT NULL REFERENCES datasets.dataset_versions(id) ON DELETE CASCADE,
    agent_version_id    UUID NOT NULL REFERENCES core.agent_versions(id) ON DELETE CASCADE,
    name                VARCHAR(200) NOT NULL,
    cron_expression     VARCHAR(100) NOT NULL DEFAULT '0 * * * *',
    evaluators          JSONB NOT NULL DEFAULT '[]'::jsonb,
    is_active           BOOLEAN NOT NULL DEFAULT true,
    last_run_at         TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Migration 002: Phase 3 Schemas (Datasets, Dataset Versions, Dataset Cases)
-- Exact DDL from DATABASE_DESIGN.md §3

CREATE TABLE IF NOT EXISTS datasets.datasets (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    name            VARCHAR(200) NOT NULL,
    description     TEXT,
    created_by      UUID REFERENCES identity.users(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, name)
);

CREATE TABLE IF NOT EXISTS datasets.dataset_versions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_id      UUID NOT NULL REFERENCES datasets.datasets(id) ON DELETE CASCADE,
    version         INTEGER NOT NULL,
    description     TEXT,
    manifest_hash   VARCHAR(64) NOT NULL,   -- sha256 over all cases in this version
    created_by      UUID REFERENCES identity.users(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (dataset_id, version)
);

CREATE INDEX IF NOT EXISTS idx_dataset_versions_dataset ON datasets.dataset_versions(dataset_id);

CREATE TABLE IF NOT EXISTS datasets.dataset_cases (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_version_id     UUID NOT NULL REFERENCES datasets.dataset_versions(id) ON DELETE CASCADE,
    case_key               VARCHAR(200) NOT NULL,
    input                  TEXT NOT NULL,
    expected_output        TEXT,
    expected_trajectory    JSONB,                    -- ordered list of {tool, arguments?}
    constraints            JSONB NOT NULL DEFAULT '{}',
    metadata               JSONB NOT NULL DEFAULT '{}',
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (dataset_version_id, case_key)
);

CREATE INDEX IF NOT EXISTS idx_dataset_cases_version ON datasets.dataset_cases(dataset_version_id);

-- Attach foreign key constraint from tracing.sessions to datasets.dataset_cases
DO $$ BEGIN
    ALTER TABLE tracing.sessions ADD CONSTRAINT fk_sessions_dataset_case FOREIGN KEY (dataset_case_id) REFERENCES datasets.dataset_cases(id);
EXCEPTION
    WHEN duplicate_object THEN null;
END $$;

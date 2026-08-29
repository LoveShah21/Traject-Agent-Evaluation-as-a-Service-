-- Migration 001: Phase 1-2 Schemas (Identity stub, Core, Tracing)
-- Exact DDL from DATABASE_DESIGN.md §1, §2, §6

-- 1. Identity Schema (Minimal stub to satisfy created_by references)
CREATE TABLE IF NOT EXISTS identity.users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email           VARCHAR(320) NOT NULL UNIQUE,
    name            VARCHAR(200) NOT NULL,
    password_hash   VARCHAR(255),
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

DO $$ BEGIN
    CREATE TYPE identity.workspace_role AS ENUM ('OWNER', 'ADMIN', 'ENGINEER', 'VIEWER');
EXCEPTION
    WHEN duplicate_object THEN null;
END $$;

-- 2. Core Schema
CREATE TABLE IF NOT EXISTS core.workspaces (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            VARCHAR(200) NOT NULL,
    slug            VARCHAR(100) NOT NULL UNIQUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS identity.workspace_members (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    UUID NOT NULL REFERENCES core.workspaces(id) ON DELETE CASCADE,
    user_id         UUID NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
    role            identity.workspace_role NOT NULL DEFAULT 'VIEWER',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_workspace_members_user ON identity.workspace_members(user_id);

CREATE TABLE IF NOT EXISTS core.projects (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    UUID NOT NULL REFERENCES core.workspaces(id) ON DELETE CASCADE,
    name            VARCHAR(200) NOT NULL,
    slug            VARCHAR(100) NOT NULL,
    description     TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, slug)
);

CREATE INDEX IF NOT EXISTS idx_projects_workspace ON core.projects(workspace_id);

CREATE TABLE IF NOT EXISTS core.agents (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    name            VARCHAR(200) NOT NULL,
    description     TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, name)
);

CREATE INDEX IF NOT EXISTS idx_agents_project ON core.agents(project_id);

CREATE TABLE IF NOT EXISTS core.agent_versions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    agent_id        UUID NOT NULL REFERENCES core.agents(id) ON DELETE CASCADE,
    version         VARCHAR(50) NOT NULL,
    commit_sha      VARCHAR(40),
    model_provider  VARCHAR(50),
    model_name      VARCHAR(100),
    prompt_hash     VARCHAR(64),
    config_hash     VARCHAR(64),
    metadata        JSONB NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (agent_id, version)
);

CREATE INDEX IF NOT EXISTS idx_agent_versions_agent ON core.agent_versions(agent_id);

-- 3. Tracing Schema
CREATE TABLE IF NOT EXISTS tracing.traces (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    trace_id            VARCHAR(64) NOT NULL UNIQUE,
    project_id          UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    agent_version_id    UUID REFERENCES core.agent_versions(id),
    session_id          UUID,
    start_time          TIMESTAMPTZ,
    end_time            TIMESTAMPTZ,
    status              VARCHAR(20) NOT NULL DEFAULT 'INGESTED',
    span_count          INTEGER NOT NULL DEFAULT 0,
    is_complete         BOOLEAN NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_traces_project    ON tracing.traces(project_id);
CREATE INDEX IF NOT EXISTS idx_traces_agent_ver  ON tracing.traces(agent_version_id);
CREATE INDEX IF NOT EXISTS idx_traces_start_time ON tracing.traces(start_time);

DO $$ BEGIN
    CREATE TYPE tracing.session_status AS ENUM ('PENDING', 'READY', 'ERROR');
EXCEPTION
    WHEN duplicate_object THEN null;
END $$;

CREATE TABLE IF NOT EXISTS tracing.sessions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id          UUID NOT NULL REFERENCES core.projects(id) ON DELETE CASCADE,
    trace_id            VARCHAR(64) NOT NULL REFERENCES tracing.traces(trace_id),
    dataset_case_id     UUID,  -- FK attached in Phase 3 when datasets.dataset_cases exists
    agent_version_id    UUID NOT NULL REFERENCES core.agent_versions(id),
    trajectory_hash     VARCHAR(64),
    status              tracing.session_status NOT NULL DEFAULT 'PENDING',
    started_at          TIMESTAMPTZ,
    ended_at            TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_sessions_project      ON tracing.sessions(project_id);
CREATE INDEX IF NOT EXISTS idx_sessions_agent_ver    ON tracing.sessions(agent_version_id);
CREATE INDEX IF NOT EXISTS idx_sessions_dataset_case ON tracing.sessions(dataset_case_id);
CREATE INDEX IF NOT EXISTS idx_sessions_started      ON tracing.sessions(started_at);

-- Add foreign key from traces to sessions
DO $$ BEGIN
    ALTER TABLE tracing.traces ADD CONSTRAINT fk_traces_session FOREIGN KEY (session_id) REFERENCES tracing.sessions(id);
EXCEPTION
    WHEN duplicate_object THEN null;
END $$;

-- Insert default single-user and workspace for local development / testing
INSERT INTO identity.users (id, email, name, is_active)
VALUES ('00000000-0000-0000-0000-000000000001', 'admin@traject.local', 'Default Admin', TRUE)
ON CONFLICT (email) DO NOTHING;

INSERT INTO core.workspaces (id, name, slug)
VALUES ('00000000-0000-0000-0000-000000000001', 'Default Workspace', 'default')
ON CONFLICT (slug) DO NOTHING;

INSERT INTO identity.workspace_members (workspace_id, user_id, role)
VALUES ('00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000001', 'OWNER')
ON CONFLICT (workspace_id, user_id) DO NOTHING;

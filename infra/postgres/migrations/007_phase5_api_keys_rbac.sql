-- Traject migration 007 — credentials for RBAC enforcement (FR-13)
--
-- SYSTEM_DESIGN.md §15 requires authenticated principals and workspace/project
-- level authorization on every resource query. PRD §19's scope note sets the
-- MVP shape: a single workspace with API-key authentication, with OIDC deferred.
--
-- identity.workspace_members already carries the OWNER/ADMIN/ENGINEER/VIEWER
-- role. What was missing was any credential to authenticate a principal with,
-- so nothing could be enforced. This adds one.

CREATE TABLE IF NOT EXISTS identity.api_keys (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         UUID NOT NULL REFERENCES identity.users(id) ON DELETE CASCADE,
    name            VARCHAR(200) NOT NULL,
    -- SHA-256 of the presented key. The plaintext key is never stored.
    key_hash        CHAR(64) NOT NULL UNIQUE,
    -- Leading characters of the key, for identifying it in a UI or audit log.
    key_prefix      VARCHAR(16) NOT NULL,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    last_used_at    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_api_keys_user ON identity.api_keys(user_id);
CREATE INDEX IF NOT EXISTS idx_api_keys_active ON identity.api_keys(is_active);

-- ─────────────────────────────────────────────────────────────────────────────
-- Seed one principal per role in the default workspace so the deployment has
-- something to authenticate as, and so the RBAC boundary is demonstrable.
-- These keys are development credentials and are documented as such in
-- .env.example; a real deployment issues its own.
-- ─────────────────────────────────────────────────────────────────────────────

INSERT INTO identity.users (id, email, name) VALUES
    ('00000000-0000-0000-0000-0000000000e1', 'engineer@traject.local', 'Default Engineer'),
    ('00000000-0000-0000-0000-0000000000d1', 'viewer@traject.local',   'Default Viewer'),
    ('00000000-0000-0000-0000-0000000000c1', 'collector@traject.local','Trace Ingestion Service')
ON CONFLICT (email) DO NOTHING;

INSERT INTO identity.workspace_members (workspace_id, user_id, role)
SELECT '00000000-0000-0000-0000-000000000001', u.id, r.role::identity.workspace_role
FROM (VALUES
    ('engineer@traject.local',  'ENGINEER'),
    ('viewer@traject.local',    'VIEWER'),
    ('collector@traject.local', 'ENGINEER')
) AS r(email, role)
JOIN identity.users u ON u.email = r.email
ON CONFLICT (workspace_id, user_id) DO NOTHING;

-- sha256 of each development key (see .env.example for the plaintext values).
INSERT INTO identity.api_keys (user_id, name, key_hash, key_prefix)
SELECT u.id, k.name, k.key_hash, k.key_prefix
FROM (VALUES
    ('admin@traject.local',     'bootstrap-owner',    encode(digest('traject_dev_owner_key',     'sha256'), 'hex'), 'traject_dev_own'),
    ('engineer@traject.local',  'bootstrap-engineer', encode(digest('traject_dev_engineer_key',  'sha256'), 'hex'), 'traject_dev_eng'),
    ('viewer@traject.local',    'bootstrap-viewer',   encode(digest('traject_dev_viewer_key',    'sha256'), 'hex'), 'traject_dev_vie'),
    ('collector@traject.local', 'trace-ingestion',    encode(digest('traject_dev_collector_key', 'sha256'), 'hex'), 'traject_dev_col')
) AS k(email, name, key_hash, key_prefix)
JOIN identity.users u ON u.email = k.email
ON CONFLICT (key_hash) DO NOTHING;

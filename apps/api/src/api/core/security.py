"""Authentication and workspace role authorization.

SYSTEM_DESIGN.md §15 requires authenticated principals and workspace/project
level authorization on every resource query. PRD §19 scopes the MVP to a single
workspace with API-key authentication, deferring OIDC; this module implements
that shape against the roles already modelled in `identity.workspace_members`.

A request presents `Authorization: Bearer <api-key>`. The key is hashed and
looked up in `identity.api_keys`, which resolves a user, which resolves that
user's role in the workspace owning the resource being touched. Endpoints
declare the minimum role they need with `require_role(...)`.
"""
import hashlib
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional
from uuid import UUID

from api.config import settings
from api.core.database import db_manager
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

logger = logging.getLogger("traject.security")

# Role hierarchy from DATABASE_DESIGN.md §1 — higher grants everything lower.
ROLE_RANK = {
    "VIEWER": 0,
    "ENGINEER": 1,
    "ADMIN": 2,
    "OWNER": 3,
}

VIEWER = "VIEWER"
ENGINEER = "ENGINEER"
ADMIN = "ADMIN"
OWNER = "OWNER"

# `auto_error=False` so a missing header produces our own 401 with a useful
# message rather than FastAPI's bare "Not authenticated".
_bearer = HTTPBearer(auto_error=False, scheme_name="TrajectApiKey")


def hash_api_key(raw_key: str) -> str:
    """Hashes a presented API key the same way migration 007 stores it."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Principal:
    """The authenticated caller and the role they hold in a workspace."""
    user_id: UUID
    email: str
    api_key_id: UUID
    workspace_id: Optional[UUID]
    role: str
    memberships: Dict[UUID, str] = field(default_factory=dict)

    def has_at_least(self, required_role: str) -> bool:
        return ROLE_RANK.get(self.role, -1) >= ROLE_RANK.get(required_role, 99)

    def accessible_workspace_ids(self) -> Optional[List[UUID]]:
        """Returns workspace IDs the caller belongs to, or None when auth is disabled."""
        if not settings.AUTH_ENABLED or self.user_id == UUID(int=0):
            return None
        if self.memberships:
            return list(self.memberships.keys())
        if self.workspace_id is not None:
            return [self.workspace_id]
        return []

    def require_workspace(self, workspace_id: Optional[UUID], minimum_role: str = VIEWER) -> None:
        """Enforces that the caller holds at least `minimum_role` in `workspace_id`."""
        if not settings.AUTH_ENABLED or self.user_id == UUID(int=0):
            return
        if workspace_id is None:
            return
        ws_role = self.memberships.get(workspace_id)
        if ws_role is None and self.workspace_id == workspace_id:
            ws_role = self.role
        if ws_role is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No membership in the workspace owning this resource.",
            )
        if ROLE_RANK.get(ws_role, -1) < ROLE_RANK.get(minimum_role, 99):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Role '{ws_role}' is not permitted to perform this action; "
                    f"'{minimum_role}' or higher is required."
                ),
            )


async def _lookup_key(raw_key: str) -> Optional[dict]:
    """Resolves an API key to its user and workspace memberships."""
    if not db_manager.pg_pool:
        return None
    key_hash = hash_api_key(raw_key)
    try:
        async with db_manager.pg_pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT k.id AS api_key_id, u.id AS user_id, u.email, u.is_active AS user_active
                FROM identity.api_keys k
                JOIN identity.users u ON u.id = k.user_id
                WHERE k.key_hash = $1 AND k.is_active = TRUE;
                """,
                key_hash,
            )
            if row is None or not row["user_active"]:
                return None
            await conn.execute(
                "UPDATE identity.api_keys SET last_used_at = now() WHERE id = $1;",
                row["api_key_id"],
            )
            memberships = await conn.fetch(
                """
                SELECT workspace_id, role::text AS role
                FROM identity.workspace_members
                WHERE user_id = $1;
                """,
                row["user_id"],
            )
            return {
                "api_key_id": row["api_key_id"],
                "user_id": row["user_id"],
                "email": row["email"],
                "memberships": [dict(m) for m in memberships],
            }
    except Exception as e:
        logger.error(f"API key lookup failed: {e}")
        return None


async def _workspace_for_project(project_id: UUID) -> Optional[UUID]:
    """Finds the workspace that owns a project, for scoping the role check."""
    if not db_manager.pg_pool:
        return None
    async with db_manager.pg_pool.acquire() as conn:
        return await conn.fetchval(
            "SELECT workspace_id FROM core.projects WHERE id = $1;", project_id
        )


def _parse_uuid(raw: object) -> Optional[UUID]:
    if raw is None:
        return None
    try:
        return UUID(str(raw))
    except Exception:
        return None


async def _workspace_for_request(request: Request) -> Optional[UUID]:
    """Resolves the owning workspace for project- or resource-scoped requests."""
    if not db_manager.pg_pool:
        return None

    path = request.path_params
    query = request.query_params
    body: Dict[str, object] = {}
    if request.method in ("POST", "PUT", "PATCH"):
        try:
            parsed = await request.json()
            if isinstance(parsed, dict):
                body = parsed
        except Exception:
            body = {}

    ws_id = _parse_uuid(path.get("workspace_id") or query.get("workspace_id") or body.get("workspace_id"))
    if ws_id is not None:
        return ws_id

    project_id = _parse_uuid(path.get("project_id") or query.get("project_id") or body.get("project_id"))
    if project_id is not None:
        return await _workspace_for_project(project_id)

    async with db_manager.pg_pool.acquire() as conn:
        agent_id = _parse_uuid(path.get("agent_id"))
        if agent_id is not None:
            return await conn.fetchval(
                "SELECT p.workspace_id FROM core.agents a JOIN core.projects p ON p.id = a.project_id WHERE a.id = $1;",
                agent_id,
            )

        dataset_id = _parse_uuid(path.get("dataset_id"))
        if dataset_id is not None:
            return await conn.fetchval(
                "SELECT p.workspace_id FROM datasets.datasets d JOIN core.projects p ON p.id = d.project_id WHERE d.id = $1;",
                dataset_id,
            )

        version_id = _parse_uuid(path.get("version_id"))
        if version_id is not None:
            return await conn.fetchval(
                """
                SELECT p.workspace_id
                FROM datasets.dataset_versions dv
                JOIN datasets.datasets d ON d.id = dv.dataset_id
                JOIN core.projects p ON p.id = d.project_id
                WHERE dv.id = $1;
                """,
                version_id,
            )

        evaluator_id = _parse_uuid(path.get("evaluator_id"))
        if evaluator_id is not None:
            return await conn.fetchval(
                "SELECT p.workspace_id FROM evaluation.evaluators e JOIN core.projects p ON p.id = e.project_id WHERE e.id = $1;",
                evaluator_id,
            )

        run_id = _parse_uuid(path.get("run_id") or path.get("evaluation_run_id"))
        if run_id is not None:
            return await conn.fetchval(
                "SELECT p.workspace_id FROM evaluation.evaluation_runs r JOIN core.projects p ON p.id = r.project_id WHERE r.id = $1;",
                run_id,
            )

        event_id = _parse_uuid(path.get("event_id"))
        if event_id is not None:
            return await conn.fetchval(
                "SELECT p.workspace_id FROM regression.regression_events ev JOIN core.projects p ON p.id = ev.project_id WHERE ev.id = $1;",
                event_id,
            )

        session_id = _parse_uuid(path.get("session_id"))
        if session_id is not None:
            return await conn.fetchval(
                "SELECT p.workspace_id FROM tracing.sessions s JOIN core.projects p ON p.id = s.project_id WHERE s.id = $1;",
                session_id,
            )

        trace_id = path.get("trace_id")
        if trace_id:
            return await conn.fetchval(
                "SELECT p.workspace_id FROM tracing.traces t JOIN core.projects p ON p.id = t.project_id WHERE t.trace_id = $1;",
                str(trace_id),
            )

    return None


async def verify_run_access(principal: Principal, run_id: UUID, minimum_role: str = VIEWER) -> None:
    """Verifies the caller has access to the workspace owning `run_id`."""
    if not db_manager.pg_pool or not settings.AUTH_ENABLED or principal.user_id == UUID(int=0):
        return
    async with db_manager.pg_pool.acquire() as conn:
        ws_id = await conn.fetchval(
            "SELECT p.workspace_id FROM evaluation.evaluation_runs r JOIN core.projects p ON p.id = r.project_id WHERE r.id = $1;",
            run_id,
        )
    if ws_id is not None:
        principal.require_workspace(ws_id, minimum_role)


async def verify_otlp_span_access(principal: Principal, flat_spans: List[Dict[str, object]]) -> None:
    """Verifies the caller has ENGINEER access to every project/agent_version tagged in OTLP spans."""
    if not db_manager.pg_pool or not settings.AUTH_ENABLED or principal.user_id == UUID(int=0):
        return

    project_ids = set()
    agent_version_ids = set()
    for span in flat_spans:
        for source in ("attributes", "resource_attributes"):
            attrs = span.get(source) or {}
            if not isinstance(attrs, dict):
                continue
            pid = _parse_uuid(attrs.get("traject.project_id"))
            if pid is not None:
                project_ids.add(pid)
            avid = _parse_uuid(attrs.get("traject.agent_version_id"))
            if avid is not None:
                agent_version_ids.add(avid)

    async with db_manager.pg_pool.acquire() as conn:
        for pid in project_ids:
            ws_id = await conn.fetchval("SELECT workspace_id FROM core.projects WHERE id = $1;", pid)
            if ws_id is None:
                raise HTTPException(status_code=404, detail=f"Project '{pid}' not found")
            principal.require_workspace(ws_id, ENGINEER)

        for avid in agent_version_ids:
            row = await conn.fetchrow(
                """
                SELECT p.workspace_id, a.project_id
                FROM core.agent_versions av
                JOIN core.agents a ON a.id = av.agent_id
                JOIN core.projects p ON p.id = a.project_id
                WHERE av.id = $1;
                """,
                avid,
            )
            if row is None:
                raise HTTPException(status_code=404, detail=f"Agent version '{avid}' not found")
            principal.require_workspace(row["workspace_id"], ENGINEER)
            if project_ids and row["project_id"] not in project_ids:
                raise HTTPException(
                    status_code=403,
                    detail="Agent version does not belong to the tagged project.",
                )


async def get_principal(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> Principal:
    """Authenticates the caller and resolves their role for this request."""
    if not settings.AUTH_ENABLED:
        # Explicitly disabled (single-user local development). The principal is
        # synthetic and holds OWNER so behaviour matches the pre-RBAC API.
        return Principal(
            user_id=UUID(int=0),
            email="auth-disabled@traject.local",
            api_key_id=UUID(int=0),
            workspace_id=None,
            role=OWNER,
        )

    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing API key. Send 'Authorization: Bearer <api-key>'.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    record = await _lookup_key(credentials.credentials)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or inactive API key.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    memberships = {m["workspace_id"]: m["role"] for m in record["memberships"]}
    if not memberships:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API key is not a member of any workspace.",
        )

    workspace_id = await _workspace_for_request(request)

    if workspace_id is not None:
        role = memberships.get(workspace_id)
        if role is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No membership in the workspace owning this resource.",
            )
    else:
        # Request is not scoped to a resource (unfiltered listing endpoints, health,
        # etc.). Use the caller's strongest membership; list endpoints filter by
        # `principal.accessible_workspace_ids()`.
        workspace_id, role = max(
            memberships.items(), key=lambda kv: ROLE_RANK.get(kv[1], -1)
        )

    return Principal(
        user_id=record["user_id"],
        email=record["email"],
        api_key_id=record["api_key_id"],
        workspace_id=workspace_id,
        role=role,
        memberships=memberships,
    )


def require_role(minimum_role: str):
    """Builds a dependency enforcing a minimum workspace role.

    Usage: `@router.post(..., dependencies=[Depends(require_role(ENGINEER))])`
    """

    async def _dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if not principal.has_at_least(minimum_role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Role '{principal.role}' is not permitted to perform this action; "
                    f"'{minimum_role}' or higher is required."
                ),
            )
        return principal

    return _dependency


# Convenience dependencies for the two levels the API actually distinguishes.
require_viewer = require_role(VIEWER)
require_engineer = require_role(ENGINEER)
require_admin = require_role(ADMIN)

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
from dataclasses import dataclass
from typing import Optional
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from api.config import settings
from api.core.database import db_manager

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

    def has_at_least(self, required_role: str) -> bool:
        return ROLE_RANK.get(self.role, -1) >= ROLE_RANK.get(required_role, 99)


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
    try:
        async with db_manager.pg_pool.acquire() as conn:
            return await conn.fetchval(
                "SELECT workspace_id FROM core.projects WHERE id = $1;", project_id
            )
    except Exception as e:
        logger.error(f"Workspace lookup for project {project_id} failed: {e}")
        return None


async def _project_id_from_request(request: Request) -> Optional[UUID]:
    """Extracts the project this request targets, if it names one.

    Checks the path parameters, then the query string, then the JSON body. The
    body is read from the cached copy Starlette keeps, so the route handler can
    still parse it afterwards.
    """
    raw = request.path_params.get("project_id") or request.query_params.get("project_id")

    if raw is None and request.method in ("POST", "PUT", "PATCH"):
        try:
            body = await request.json()
            if isinstance(body, dict):
                raw = body.get("project_id")
        except Exception:
            raw = None

    if raw is None:
        return None
    try:
        return UUID(str(raw))
    except Exception:
        return None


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

    project_id = await _project_id_from_request(request)
    workspace_id = await _workspace_for_project(project_id) if project_id else None

    if workspace_id is not None:
        role = memberships.get(workspace_id)
        if role is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No membership in the workspace owning this project.",
            )
    else:
        # Request is not scoped to a project (listing endpoints, health, and so
        # on). Use the caller's strongest membership.
        workspace_id, role = max(
            memberships.items(), key=lambda kv: ROLE_RANK.get(kv[1], -1)
        )

    return Principal(
        user_id=record["user_id"],
        email=record["email"],
        api_key_id=record["api_key_id"],
        workspace_id=workspace_id,
        role=role,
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

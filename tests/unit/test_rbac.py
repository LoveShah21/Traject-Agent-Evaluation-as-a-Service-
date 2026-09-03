"""RBAC enforcement tests (FR-13, SYSTEM_DESIGN §15).

These exercise the authorization logic in-process with a stubbed key lookup.
Enforcement against the real stack is proved in tests/integration/.
"""
import pytest
from fastapi import HTTPException

from api.core.security import (
    ADMIN,
    ENGINEER,
    OWNER,
    VIEWER,
    Principal,
    hash_api_key,
    require_role,
)
from uuid import UUID, uuid4


def _principal(role: str) -> Principal:
    return Principal(
        user_id=uuid4(),
        email=f"{role.lower()}@traject.local",
        api_key_id=uuid4(),
        workspace_id=UUID(int=1),
        role=role,
    )


def test_role_hierarchy_is_ordered():
    assert _principal(OWNER).has_at_least(ENGINEER)
    assert _principal(ADMIN).has_at_least(ENGINEER)
    assert _principal(ENGINEER).has_at_least(ENGINEER)
    assert _principal(ENGINEER).has_at_least(VIEWER)
    assert not _principal(VIEWER).has_at_least(ENGINEER)
    assert not _principal(VIEWER).has_at_least(ADMIN)


def test_unknown_role_is_denied_everything():
    rogue = _principal("SUPERUSER")
    assert not rogue.has_at_least(VIEWER)


@pytest.mark.asyncio
async def test_require_role_rejects_insufficient_role_with_403():
    dependency = require_role(ENGINEER)
    with pytest.raises(HTTPException) as exc:
        await dependency(principal=_principal(VIEWER))
    assert exc.value.status_code == 403
    assert "VIEWER" in exc.value.detail
    assert "ENGINEER" in exc.value.detail


@pytest.mark.asyncio
async def test_require_role_allows_sufficient_role():
    dependency = require_role(ENGINEER)
    principal = await dependency(principal=_principal(OWNER))
    assert principal.role == OWNER


def test_api_keys_are_stored_as_sha256_not_plaintext():
    digest = hash_api_key("traject_dev_viewer_key")
    assert len(digest) == 64
    assert digest != "traject_dev_viewer_key"
    # Deterministic, so migration 007 can seed the same value.
    assert digest == hash_api_key("traject_dev_viewer_key")


def test_write_endpoints_declare_an_engineer_dependency():
    """Guards against a write route silently losing its role gate."""
    expected = {
        "apps/api/src/api/v1/projects.py": [
            '@router.post("/projects"',
            '@router.post("/projects/{project_id}/agents"',
            '@router.post("/agents/{agent_id}/versions"',
        ],
        "apps/api/src/api/v1/datasets.py": [
            '@router.post("/datasets"',
            '@router.post("/datasets/{dataset_id}/versions"',
        ],
        "apps/api/src/api/v1/evaluations.py": [
            '@router.post("/evaluators"',
            '@router.post("/evaluators/{evaluator_id}/versions"',
            '@router.post("/evaluation-runs"',
        ],
        "apps/api/src/api/v1/regressions.py": [
            '@router.post("/regressions/{event_id}/acknowledge"',
            '@router.post("/webhooks"',
        ],
        "apps/api/src/api/v1/traces.py": [
            '@router.post("/otlp"',
        ],
    }

    for path, decorators in expected.items():
        source = open(path, encoding="utf-8").read()
        for decorator in decorators:
            index = source.find(decorator)
            assert index != -1, f"{path}: route {decorator} disappeared"
            line_end = source.index(chr(10), index)
            line = source[index:line_end]
            assert "require_engineer" in line, f"{path}: {decorator} lost its ENGINEER gate"


def test_read_routers_require_at_least_viewer():
    source = open("apps/api/src/api/v1/__init__.py", encoding="utf-8").read()
    for router in ["traces_router", "sessions_router", "projects_router",
                   "datasets_router", "evaluations_router", "regressions_router"]:
        index = source.index(f"include_router({router}")
        line = source[index:source.index(chr(10), index)]
        assert "require_viewer" in line, f"{router} is not behind authentication"
    # Health probes stay open so Kubernetes can reach them.
    health = source[source.index("include_router(health_router"):]
    health_line = health[:health.index(chr(10))]
    assert "require_" not in health_line

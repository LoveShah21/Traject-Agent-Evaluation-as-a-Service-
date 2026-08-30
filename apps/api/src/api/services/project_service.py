import hashlib
import logging
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4
from api.core.database import db_manager

logger = logging.getLogger("traject.services.project")

# Fallback in-memory stores for testing when Postgres is offline
_MEM_PROJECTS: Dict[str, Dict[str, Any]] = {
    "00000000-0000-0000-0000-000000000001": {
        "id": "00000000-0000-0000-0000-000000000001",
        "workspace_id": "00000000-0000-0000-0000-000000000001",
        "name": "Default Project",
        "slug": "default-project",
        "description": "Default Traject Project"
    }
}
_MEM_AGENTS: Dict[str, Dict[str, Any]] = {
    "00000000-0000-0000-0000-000000000001": {
        "id": "00000000-0000-0000-0000-000000000001",
        "project_id": "00000000-0000-0000-0000-000000000001",
        "name": "traject-reference-agent",
        "description": "Reference Agent"
    }
}
_MEM_AGENT_VERSIONS: Dict[str, Dict[str, Any]] = {
    "00000000-0000-0000-0000-000000000001": {
        "id": "00000000-0000-0000-0000-000000000001",
        "agent_id": "00000000-0000-0000-0000-000000000001",
        "version": "v1.0.0",
        "model_provider": "openai",
        "model_name": "gpt-4o-mini"
    }
}


class ProjectService:
    DEFAULT_PROJECT_ID = UUID("00000000-0000-0000-0000-000000000001")
    DEFAULT_WORKSPACE_ID = UUID("00000000-0000-0000-0000-000000000001")
    DEFAULT_AGENT_ID = UUID("00000000-0000-0000-0000-000000000001")
    DEFAULT_AGENT_VERSION_ID = UUID("00000000-0000-0000-0000-000000000001")

    async def ensure_defaults(self):
        """Ensures default workspace, project, agent, and version exist in Postgres."""
        if not db_manager.pg_pool:
            return
        try:
            async with db_manager.pg_pool.acquire() as conn:
                await conn.execute("""
                    INSERT INTO core.workspaces (id, name, slug)
                    VALUES ($1, 'Default Workspace', 'default')
                    ON CONFLICT (slug) DO NOTHING;
                """, self.DEFAULT_WORKSPACE_ID)

                await conn.execute("""
                    INSERT INTO core.projects (id, workspace_id, name, slug, description)
                    VALUES ($1, $2, 'Default Project', 'default-project', 'Default Traject Project')
                    ON CONFLICT (workspace_id, slug) DO NOTHING;
                """, self.DEFAULT_PROJECT_ID, self.DEFAULT_WORKSPACE_ID)

                await conn.execute("""
                    INSERT INTO core.agents (id, project_id, name, description)
                    VALUES ($1, $2, 'traject-reference-agent', 'Traject Reference Agent')
                    ON CONFLICT (project_id, name) DO NOTHING;
                """, self.DEFAULT_AGENT_ID, self.DEFAULT_PROJECT_ID)

                await conn.execute("""
                    INSERT INTO core.agent_versions (id, agent_id, version, model_provider, model_name)
                    VALUES ($1, $2, 'v1.0.0', 'openai', 'gpt-4o-mini')
                    ON CONFLICT (agent_id, version) DO NOTHING;
                """, self.DEFAULT_AGENT_VERSION_ID, self.DEFAULT_AGENT_ID)
        except Exception as e:
            logger.warning(f"Error ensuring defaults in DB: {e}")

    async def get_projects(self) -> List[Dict[str, Any]]:
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    rows = await conn.fetch("SELECT * FROM core.projects ORDER BY created_at DESC;")
                    return [dict(r) for r in rows]
            except Exception as e:
                logger.error(f"Error querying projects: {e}")
        return list(_MEM_PROJECTS.values())

    async def create_project(self, name: str, slug: str, description: Optional[str] = None, workspace_id: Optional[UUID] = None) -> Dict[str, Any]:
        ws_id = workspace_id or self.DEFAULT_WORKSPACE_ID
        proj_id = uuid4()
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    row = await conn.fetchrow("""
                        INSERT INTO core.projects (id, workspace_id, name, slug, description)
                        VALUES ($1, $2, $3, $4, $5)
                        RETURNING *;
                    """, proj_id, ws_id, name, slug, description)
                    return dict(row)
            except Exception as e:
                logger.error(f"Error creating project in DB: {e}")

        res = {
            "id": str(proj_id),
            "workspace_id": str(ws_id),
            "name": name,
            "slug": slug,
            "description": description
        }
        _MEM_PROJECTS[str(proj_id)] = res
        return res

    async def create_agent(self, project_id: UUID, name: str, description: Optional[str] = None) -> Dict[str, Any]:
        agent_id = uuid4()
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    row = await conn.fetchrow("""
                        INSERT INTO core.agents (id, project_id, name, description)
                        VALUES ($1, $2, $3, $4)
                        RETURNING *;
                    """, agent_id, project_id, name, description)
                    return dict(row)
            except Exception as e:
                logger.error(f"Error creating agent: {e}")

        res = {
            "id": str(agent_id),
            "project_id": str(project_id),
            "name": name,
            "description": description
        }
        _MEM_AGENTS[str(agent_id)] = res
        return res

    async def create_agent_version(
        self,
        agent_id: UUID,
        version: str,
        commit_sha: Optional[str] = None,
        model_provider: Optional[str] = None,
        model_name: Optional[str] = None,
        prompt_hash: Optional[str] = None,
        config_hash: Optional[str] = None
    ) -> Dict[str, Any]:
        ver_id = uuid4()
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    row = await conn.fetchrow("""
                        INSERT INTO core.agent_versions (
                            id, agent_id, version, commit_sha, model_provider, model_name, prompt_hash, config_hash
                        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                        RETURNING *;
                    """, ver_id, agent_id, version, commit_sha, model_provider, model_name, prompt_hash, config_hash)
                    return dict(row)
            except Exception as e:
                logger.error(f"Error creating agent version: {e}")

        res = {
            "id": str(ver_id),
            "agent_id": str(agent_id),
            "version": version,
            "commit_sha": commit_sha,
            "model_provider": model_provider,
            "model_name": model_name
        }
        _MEM_AGENT_VERSIONS[str(ver_id)] = res
        return res


project_service = ProjectService()

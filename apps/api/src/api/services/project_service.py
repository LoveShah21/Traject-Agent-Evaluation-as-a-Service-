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

    async def get_projects(self, workspace_ids: Optional[List[UUID]] = None) -> List[Dict[str, Any]]:
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                if workspace_ids is not None:
                    rows = await conn.fetch(
                        "SELECT * FROM core.projects WHERE workspace_id = ANY($1::uuid[]) ORDER BY created_at DESC;",
                        workspace_ids,
                    )
                else:
                    rows = await conn.fetch("SELECT * FROM core.projects ORDER BY created_at DESC;")
                return [dict(r) for r in rows]
        projects = list(_MEM_PROJECTS.values())
        if workspace_ids is not None:
            ws_set = {str(w) for w in workspace_ids}
            projects = [p for p in projects if str(p.get("workspace_id")) in ws_set]
        return projects

    async def create_project(self, name: str, slug: str, description: Optional[str] = None, workspace_id: Optional[UUID] = None) -> Dict[str, Any]:
        ws_id = workspace_id or self.DEFAULT_WORKSPACE_ID
        proj_id = uuid4()
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow("""
                    INSERT INTO core.projects (id, workspace_id, name, slug, description)
                    VALUES ($1, $2, $3, $4, $5)
                    RETURNING *;
                """, proj_id, ws_id, name, slug, description)
                res = dict(row)
        else:
            res = {
                "id": str(proj_id),
                "workspace_id": str(ws_id),
                "name": name,
                "slug": slug,
                "description": description
            }
            _MEM_PROJECTS[str(proj_id)] = res

        from api.services.evaluation_service import evaluation_service
        await evaluation_service.ensure_builtin_evaluators(UUID(str(res["id"])))
        return res

    async def create_agent(self, project_id: UUID, name: str, description: Optional[str] = None) -> Dict[str, Any]:
        agent_id = uuid4()
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow("""
                    INSERT INTO core.agents (id, project_id, name, description)
                    VALUES ($1, $2, $3, $4)
                    RETURNING *;
                """, agent_id, project_id, name, description)
                return dict(row)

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
        config_hash: Optional[str] = None,
        tool_schema_hash: Optional[str] = None,
        retrieval_corpus_version: Optional[str] = None,
    ) -> Dict[str, Any]:
        ver_id = uuid4()
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow("""
                    INSERT INTO core.agent_versions (
                        id, agent_id, version, commit_sha, model_provider, model_name,
                        prompt_hash, config_hash, tool_schema_hash, retrieval_corpus_version
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                    RETURNING *;
                """, ver_id, agent_id, version, commit_sha, model_provider, model_name,
                prompt_hash, config_hash, tool_schema_hash, retrieval_corpus_version)
                return dict(row)

        res = {
            "id": str(ver_id),
            "agent_id": str(agent_id),
            "version": version,
            "commit_sha": commit_sha,
            "model_provider": model_provider,
            "model_name": model_name,
            "prompt_hash": prompt_hash,
            "config_hash": config_hash,
            "tool_schema_hash": tool_schema_hash,
            "retrieval_corpus_version": retrieval_corpus_version,
        }
        _MEM_AGENT_VERSIONS[str(ver_id)] = res
        return res

    async def get_agent_version(self, agent_version_id: UUID | str) -> Optional[Dict[str, Any]]:
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT * FROM core.agent_versions WHERE id = $1;",
                    UUID(str(agent_version_id)),
                )
                return dict(row) if row else None
        return _MEM_AGENT_VERSIONS.get(str(agent_version_id))

    async def list_agents(self, project_id: Optional[UUID] = None) -> List[Dict[str, Any]]:
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                if project_id:
                    rows = await conn.fetch(
                        "SELECT * FROM core.agents WHERE project_id = $1 ORDER BY created_at DESC;",
                        project_id,
                    )
                else:
                    rows = await conn.fetch("SELECT * FROM core.agents ORDER BY created_at DESC;")
                return [dict(r) for r in rows]
        agents = list(_MEM_AGENTS.values())
        if project_id:
            agents = [a for a in agents if a.get("project_id") == str(project_id)]
        return agents

    async def list_agent_versions(self, agent_id: Optional[UUID] = None) -> List[Dict[str, Any]]:
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                if agent_id:
                    rows = await conn.fetch(
                        "SELECT * FROM core.agent_versions WHERE agent_id = $1 ORDER BY created_at DESC;",
                        agent_id,
                    )
                else:
                    rows = await conn.fetch("SELECT * FROM core.agent_versions ORDER BY created_at DESC;")
                return [dict(r) for r in rows]
        versions = list(_MEM_AGENT_VERSIONS.values())
        if agent_id:
            versions = [v for v in versions if v.get("agent_id") == str(agent_id)]
        return versions


project_service = ProjectService()

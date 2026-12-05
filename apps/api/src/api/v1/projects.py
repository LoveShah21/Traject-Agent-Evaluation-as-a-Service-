from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from api.core.security import Principal, get_principal, require_engineer
from api.services.project_service import project_service

router = APIRouter()


class CreateProjectRequest(BaseModel):
    name: str
    slug: str
    description: Optional[str] = None
    workspace_id: Optional[UUID] = None


class CreateAgentRequest(BaseModel):
    name: str
    description: Optional[str] = None


class CreateAgentVersionRequest(BaseModel):
    version: str
    commit_sha: Optional[str] = None
    model_provider: Optional[str] = "openai"
    model_name: Optional[str] = "gpt-4o-mini"
    prompt_hash: Optional[str] = None
    config_hash: Optional[str] = None
    tool_schema_hash: Optional[str] = None
    retrieval_corpus_version: Optional[str] = None


@router.get("/projects")
async def list_projects(principal: Principal = Depends(get_principal)):
    """Lists all projects in the caller's accessible workspaces."""
    projects = await project_service.get_projects(workspace_ids=principal.accessible_workspace_ids())
    return {"projects": projects, "count": len(projects)}


@router.post("/projects", dependencies=[Depends(require_engineer)])
async def create_project(req: CreateProjectRequest):
    """Creates a new project."""
    project = await project_service.create_project(
        name=req.name,
        slug=req.slug,
        description=req.description,
        workspace_id=req.workspace_id
    )
    return project


@router.get("/projects/{project_id}/agents")
async def list_agents(project_id: UUID):
    """Lists agents under a project."""
    agents = await project_service.list_agents(project_id=project_id)
    return {"agents": agents, "count": len(agents)}


@router.post("/projects/{project_id}/agents", dependencies=[Depends(require_engineer)])
async def create_agent(project_id: UUID, req: CreateAgentRequest):
    """Creates an agent under a project."""
    agent = await project_service.create_agent(
        project_id=project_id,
        name=req.name,
        description=req.description
    )
    return agent


@router.get("/agents/{agent_id}/versions")
async def list_agent_versions(agent_id: UUID):
    """Lists versions for an agent."""
    versions = await project_service.list_agent_versions(agent_id=agent_id)
    return {"versions": versions, "count": len(versions)}


@router.post("/agents/{agent_id}/versions", dependencies=[Depends(require_engineer)])
async def create_agent_version(agent_id: UUID, req: CreateAgentVersionRequest):
    """Publishes a new immutable agent version."""
    agent_ver = await project_service.create_agent_version(
        agent_id=agent_id,
        version=req.version,
        commit_sha=req.commit_sha,
        model_provider=req.model_provider,
        model_name=req.model_name,
        prompt_hash=req.prompt_hash,
        config_hash=req.config_hash,
        tool_schema_hash=req.tool_schema_hash,
        retrieval_corpus_version=req.retrieval_corpus_version,
    )
    return agent_ver

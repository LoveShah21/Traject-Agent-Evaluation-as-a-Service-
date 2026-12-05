from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from api.core.security import Principal, get_principal
from api.services.trace_service import trace_service

router = APIRouter(prefix="/sessions")


@router.get("")
async def list_sessions(
    project_id: Optional[UUID] = Query(None, description="Filter by project ID"),
    agent_version_id: Optional[UUID] = Query(None, description="Filter by agent version ID"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    principal: Principal = Depends(get_principal),
):
    """Lists agent evaluation sessions and trajectory hashes."""
    sessions = await trace_service.list_sessions(
        project_id=project_id,
        agent_version_id=agent_version_id,
        workspace_ids=principal.accessible_workspace_ids(),
        limit=limit,
        offset=offset
    )
    return {
        "sessions": sessions,
        "count": len(sessions),
        "limit": limit,
        "offset": offset
    }


@router.get("/{session_id}")
async def get_session(session_id: str):
    """Session Explorer: Retrieves session details, raw trace link, and full reconstructed canonical trajectory."""
    session = await trace_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Session with ID '{session_id}' not found")
    return session

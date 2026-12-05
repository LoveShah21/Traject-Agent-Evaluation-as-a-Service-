from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from traject_trajectory.normalizer import parse_otlp_resource_spans

from api.core.security import Principal, get_principal, require_engineer, verify_otlp_span_access
from api.services.trace_service import trace_service

router = APIRouter(prefix="/traces")


@router.post("/otlp", dependencies=[Depends(require_engineer)])
async def ingest_otlp_traces(request: Request, principal: Principal = Depends(get_principal)):
    """Ingests OpenTelemetry OTLP trace payloads (JSON)."""
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Payload must be a JSON object")

    flat_spans = parse_otlp_resource_spans(payload)
    await verify_otlp_span_access(principal, flat_spans)

    result = await trace_service.ingest_otlp_payload(payload)
    return result


@router.get("")
async def list_traces(
    project_id: Optional[UUID] = Query(None, description="Filter by project ID"),
    agent_version_id: Optional[UUID] = Query(None, description="Filter by agent version ID"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    principal: Principal = Depends(get_principal),
):
    """Lists ingested traces with status and span counts."""
    traces = await trace_service.list_traces(
        project_id=project_id,
        agent_version_id=agent_version_id,
        workspace_ids=principal.accessible_workspace_ids(),
        limit=limit,
        offset=offset
    )
    return {
        "traces": traces,
        "count": len(traces),
        "limit": limit,
        "offset": offset
    }


@router.get("/{trace_id}")
async def get_trace(trace_id: str):
    """Retrieves trace metadata and raw analytical spans from ClickHouse."""
    trace = await trace_service.get_trace(trace_id)
    if not trace:
        raise HTTPException(status_code=404, detail=f"Trace with ID '{trace_id}' not found")
    return trace

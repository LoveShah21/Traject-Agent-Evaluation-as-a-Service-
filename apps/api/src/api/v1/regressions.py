from typing import Any, Dict, List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query
from api.core.security import require_engineer
from pydantic import BaseModel
from api.services.regression_service import regression_service
from api.services.notification_service import notification_service

router = APIRouter()


class AcknowledgeRequest(BaseModel):
    acknowledged_by: Optional[UUID] = None


class WebhookCreateRequest(BaseModel):
    project_id: UUID
    kind: str  # 'SLACK', 'GENERIC', 'EMAIL'
    target_url: str
    min_severity: str = "MEDIUM"  # 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL'


@router.get("/regressions")
async def list_regressions(
    project_id: Optional[UUID] = Query(None),
    severity: Optional[str] = Query(None),
    acknowledged: Optional[bool] = Query(None)
):
    """Lists regression alert events with severity and root-cause breakdown."""
    regressions = await regression_service.list_regressions(
        project_id=project_id,
        severity=severity,
        acknowledged=acknowledged
    )
    return {"regressions": regressions, "count": len(regressions)}


@router.post("/regressions/{event_id}/acknowledge", dependencies=[Depends(require_engineer)])
async def acknowledge_regression(event_id: str, req: Optional[AcknowledgeRequest] = None):
    """Acknowledges an active regression alert."""
    ack_by = req.acknowledged_by if req else None
    updated = await regression_service.acknowledge_regression(event_id, acknowledged_by=ack_by)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Regression event '{event_id}' not found")
    return updated


@router.get("/reports/{evaluation_run_id}")
async def get_evaluation_report(evaluation_run_id: str):
    """Retrieves full evaluation report including SPC control chart data and formatted Markdown report."""
    report = await regression_service.get_report(evaluation_run_id)
    if not report:
        raise HTTPException(status_code=404, detail=f"Evaluation report for run '{evaluation_run_id}' not found")
    return report


# ─── FR-16: Outbound Webhook Management ──────────────────────────────────────

@router.post("/webhooks", dependencies=[Depends(require_engineer)])
async def register_webhook(req: WebhookCreateRequest):
    """
    FR-16: Registers an outbound alert webhook for a project.
    Supported kinds: SLACK (Block Kit payload), GENERIC (JSON), EMAIL (mailto URL).
    """
    allowed_kinds = {"SLACK", "GENERIC", "EMAIL"}
    if req.kind.upper() not in allowed_kinds:
        raise HTTPException(status_code=400, detail=f"kind must be one of {allowed_kinds}")
    allowed_severities = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
    if req.min_severity.upper() not in allowed_severities:
        raise HTTPException(status_code=400, detail=f"min_severity must be one of {allowed_severities}")
    webhook = await notification_service.register_webhook(
        project_id=req.project_id,
        kind=req.kind.upper(),
        target_url=req.target_url,
        min_severity=req.min_severity.upper(),
    )
    return webhook


@router.get("/webhooks")
async def list_webhooks(project_id: UUID = Query(..., description="Project ID to list webhooks for")):
    """FR-16: Lists all active outbound alert webhooks for a project."""
    webhooks = await notification_service.get_active_webhooks(project_id)
    return {"webhooks": webhooks, "count": len(webhooks)}


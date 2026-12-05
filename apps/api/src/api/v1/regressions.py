from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from traject_regression import generate_csv_report

from api.core.security import Principal, get_principal, require_engineer, verify_run_access
from api.services.evaluation_service import evaluation_service
from api.services.notification_service import notification_service
from api.services.regression_service import regression_service

router = APIRouter()


class AcknowledgeRequest(BaseModel):
    acknowledged_by: Optional[UUID] = None


class WebhookCreateRequest(BaseModel):
    project_id: UUID
    kind: str  # 'SLACK', 'GENERIC', 'EMAIL'
    target_url: str
    min_severity: str = "MEDIUM"  # 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL'


class ComparisonRequest(BaseModel):
    baseline_run_id: UUID
    candidate_run_id: UUID
    metric_name: str = "composite_score"


@router.get("/regressions")
async def list_regressions(
    project_id: Optional[UUID] = Query(None),
    severity: Optional[str] = Query(None),
    acknowledged: Optional[bool] = Query(None),
    principal: Principal = Depends(get_principal),
):
    """Lists regression alert events with severity and root-cause breakdown."""
    regressions = await regression_service.list_regressions(
        project_id=project_id,
        severity=severity,
        acknowledged=acknowledged,
        workspace_ids=principal.accessible_workspace_ids(),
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


@router.get("/score-history")
async def get_score_history(
    project_id: Optional[UUID] = Query(None),
    agent_version_id: Optional[UUID] = Query(None),
    dataset_version_id: Optional[UUID] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    principal: Principal = Depends(get_principal),
):
    """Returns chronological run scores with Shewhart SPC control limits for trend charts."""
    return await regression_service.get_score_history(
        project_id=project_id,
        agent_version_id=agent_version_id,
        dataset_version_id=dataset_version_id,
        limit=limit,
        workspace_ids=principal.accessible_workspace_ids(),
    )


@router.get("/alerts")
async def list_alerts(
    project_id: Optional[UUID] = Query(None),
    severity: Optional[str] = Query(None),
    acknowledged: Optional[bool] = Query(None),
    principal: Principal = Depends(get_principal),
):
    """Lists regression alerts across projects."""
    alerts = await regression_service.list_regressions(
        project_id=project_id,
        severity=severity,
        acknowledged=acknowledged,
        workspace_ids=principal.accessible_workspace_ids(),
    )
    return {"alerts": alerts, "count": len(alerts)}


@router.post("/comparisons")
async def compare_runs_endpoint(
    req: ComparisonRequest,
    principal: Principal = Depends(get_principal),
):
    """Compares two evaluation runs statistically and returns per-case diffs."""
    await verify_run_access(principal, req.baseline_run_id)
    await verify_run_access(principal, req.candidate_run_id)
    try:
        return await regression_service.compare_evaluation_runs(
            baseline_run_id=req.baseline_run_id,
            candidate_run_id=req.candidate_run_id,
            metric_name=req.metric_name,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/reports/{evaluation_run_id}")
async def get_evaluation_report(
    evaluation_run_id: str,
    format: Optional[str] = Query(None, description="Optional export format: json, md, or csv"),
):
    """Retrieves full evaluation report including SPC control chart data and formatted Markdown/CSV report."""
    report = await regression_service.get_report(evaluation_run_id)
    if not report:
        raise HTTPException(status_code=404, detail=f"Evaluation report for run '{evaluation_run_id}' not found")
    if format and format.lower() == "csv":
        csv_body = report.get("report_csv")
        if csv_body is None:
            results = await evaluation_service.get_run_results(evaluation_run_id)
            csv_body = generate_csv_report(results)
        return Response(
            content=csv_body,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="report_{evaluation_run_id}.csv"'},
        )
    return report


# ─── FR-16: Outbound Webhook Management ──────────────────────────────────────

@router.post("/webhooks", dependencies=[Depends(require_engineer)])
async def register_webhook(req: WebhookCreateRequest):
    """
    FR-16: Registers an outbound alert webhook for a project.
    Supported kinds: SLACK (Block Kit payload), GENERIC (JSON).
    """
    allowed_kinds = {"SLACK", "GENERIC"}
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


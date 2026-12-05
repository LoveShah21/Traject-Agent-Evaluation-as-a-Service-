from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field

from api.core.security import Principal, get_principal, require_engineer
from api.services.evaluation_service import evaluation_service

router = APIRouter()


class CreateEvaluatorRequest(BaseModel):
    project_id: UUID
    name: str
    evaluator_type: str
    description: Optional[str] = None
    is_builtin: bool = False


class CreateEvaluatorVersionRequest(BaseModel):
    version: int
    code_ref: Optional[str] = None
    config: Dict[str, Any] = Field(default_factory=dict)
    prompt_template: Optional[str] = None
    rubric: Optional[Dict[str, Any]] = None
    model_provider: Optional[str] = None
    model_name: Optional[str] = None
    temperature: Optional[float] = None


class EvaluatorRunConfig(BaseModel):
    evaluator_version_id: UUID
    evaluator_type: Optional[str] = "trajectory_match"
    code_ref: Optional[str] = None
    weight: float = 1.0
    # DATABASE_DESIGN.md §4: if true, failing this evaluator fails the case
    # regardless of the weighted composite score.
    is_required: bool = False
    config: Dict[str, Any] = Field(default_factory=dict)


class TriggerEvaluationRunRequest(BaseModel):
    project_id: UUID
    dataset_version_id: UUID
    agent_version_id: UUID
    name: Optional[str] = None
    trigger: str = "MANUAL"
    run_type: str = "CANDIDATE"  # BASELINE | CANDIDATE | PRODUCTION | BENCHMARK
    baseline_run_id: Optional[UUID] = None
    idempotency_key: Optional[str] = None
    evaluators: List[EvaluatorRunConfig]


@router.get("/evaluators")
async def list_evaluators(
    project_id: Optional[UUID] = Query(None),
    principal: Principal = Depends(get_principal),
):
    """Lists evaluators and their versions for a project."""
    evaluators = await evaluation_service.list_evaluators(
        project_id=project_id,
        workspace_ids=principal.accessible_workspace_ids(),
    )
    return {"evaluators": evaluators, "count": len(evaluators)}


@router.post("/evaluators", dependencies=[Depends(require_engineer)])
async def create_evaluator(req: CreateEvaluatorRequest):
    """Creates a custom evaluator definition."""
    evaluator = await evaluation_service.create_evaluator(
        project_id=req.project_id,
        name=req.name,
        evaluator_type=req.evaluator_type,
        description=req.description,
        is_builtin=req.is_builtin
    )
    return evaluator


@router.post("/evaluators/{evaluator_id}/versions", dependencies=[Depends(require_engineer)])
async def create_evaluator_version(evaluator_id: UUID, req: CreateEvaluatorVersionRequest):
    """Publishes a new immutable evaluator version with configuration or rubric."""
    version = await evaluation_service.create_evaluator_version(
        evaluator_id=evaluator_id,
        version=req.version,
        code_ref=req.code_ref,
        config=req.config,
        prompt_template=req.prompt_template,
        rubric=req.rubric,
        model_provider=req.model_provider,
        model_name=req.model_name,
        temperature=req.temperature
    )
    return version


@router.post("/evaluation-runs", dependencies=[Depends(require_engineer)])
async def trigger_evaluation_run(
    req: TriggerEvaluationRunRequest,
    response: Response,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
):
    """Triggers an immutable evaluation run (202 PENDING when queued to Redis worker)."""
    eval_configs = [e.model_dump() for e in req.evaluators]
    try:
        run = await evaluation_service.trigger_evaluation_run(
            project_id=req.project_id,
            dataset_version_id=req.dataset_version_id,
            agent_version_id=req.agent_version_id,
            evaluator_configs=eval_configs,
            name=req.name,
            trigger=req.trigger,
            run_type=req.run_type,
            baseline_run_id=req.baseline_run_id,
            idempotency_key=idempotency_key or req.idempotency_key,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if run.get("status") == "PENDING":
        response.status_code = 202
    return run


@router.get("/evaluation-runs")
async def list_evaluation_runs(
    project_id: Optional[UUID] = Query(None),
    agent_version_id: Optional[UUID] = Query(None),
    principal: Principal = Depends(get_principal),
):
    """Lists evaluation runs."""
    runs = await evaluation_service.list_runs(
        project_id=project_id,
        agent_version_id=agent_version_id,
        workspace_ids=principal.accessible_workspace_ids(),
    )
    return {"runs": runs, "count": len(runs)}


@router.get("/runs")
async def list_runs_alias(
    project_id: Optional[UUID] = Query(None),
    agent_version_id: Optional[UUID] = Query(None),
    principal: Principal = Depends(get_principal),
):
    """PRD alias for listing evaluation runs."""
    runs = await evaluation_service.list_runs(
        project_id=project_id,
        agent_version_id=agent_version_id,
        workspace_ids=principal.accessible_workspace_ids(),
    )
    return {"runs": runs, "count": len(runs)}


@router.get("/evaluation-runs/{run_id}")
async def get_evaluation_run(run_id: str):
    """Gets evaluation run status and composite score."""
    run = await evaluation_service.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Evaluation run '{run_id}' not found")
    return run


@router.get("/runs/{run_id}")
async def get_run_alias(run_id: str):
    """PRD alias for getting a single evaluation run."""
    run = await evaluation_service.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Evaluation run '{run_id}' not found")
    return run


@router.get("/evaluation-runs/{run_id}/results")
async def get_evaluation_run_results(run_id: str):
    """Gets granular case evaluation results and structured evidence diffs."""
    results = await evaluation_service.get_run_results(run_id)
    return {"results": results, "count": len(results)}


@router.get("/runs/{run_id}/sessions")
async def get_run_sessions(run_id: str):
    """Gets per-session evaluated scores, statuses, and evidence for an evaluation run."""
    run = await evaluation_service.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Evaluation run '{run_id}' not found")
    sessions = await evaluation_service.get_run_sessions(run_id)
    return {"run_id": run_id, "sessions": sessions, "count": len(sessions)}


class CreateScheduleRequest(BaseModel):
    project_id: UUID
    dataset_version_id: UUID
    agent_version_id: UUID
    name: str
    cron_expression: str = "0 * * * *"
    evaluators: List[EvaluatorRunConfig]


@router.get("/schedules")
async def list_schedules(
    project_id: Optional[UUID] = Query(None),
    principal: Principal = Depends(get_principal),
):
    """Lists recurring evaluation schedules."""
    schedules = await evaluation_service.list_schedules(
        project_id=project_id,
        workspace_ids=principal.accessible_workspace_ids(),
    )
    return {"schedules": schedules, "count": len(schedules)}


@router.post("/schedules", status_code=201, dependencies=[Depends(require_engineer)])
async def create_schedule(req: CreateScheduleRequest):
    """Creates a recurring evaluation schedule for new traces."""
    return await evaluation_service.create_schedule(
        project_id=req.project_id,
        dataset_version_id=req.dataset_version_id,
        agent_version_id=req.agent_version_id,
        name=req.name,
        cron_expression=req.cron_expression,
        evaluators=[e.model_dump() for e in req.evaluators],
    )


@router.post("/schedules/{schedule_id}/trigger", status_code=202, dependencies=[Depends(require_engineer)])
async def trigger_schedule_now(
    schedule_id: UUID,
    project_id: UUID = Query(...),
):
    """Triggers a registered evaluation schedule immediately."""
    run = await evaluation_service.trigger_schedule(str(schedule_id))
    if not run:
        raise HTTPException(status_code=404, detail="Schedule not found")
    return run

from datetime import datetime, timezone
import json
import logging
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4
from api.core.database import db_manager
from api.services.evaluation_service import evaluation_service
from api.services.notification_service import notification_service
from traject_regression import (
    analyze_root_cause,
    evaluate_spc_rules,
    generate_evaluation_report,
    EvaluationReportOutput,
)

logger = logging.getLogger("traject.services.regression")

# In-memory fallback stores
_MEM_REGRESSION_EVENTS: Dict[str, Dict[str, Any]] = {}
_MEM_EVALUATION_REPORTS: Dict[str, Dict[str, Any]] = {}


class RegressionService:
    async def analyze_and_report_run(self, run_id: UUID) -> EvaluationReportOutput:
        """Executes SPC regression detection, RCA attribution, and report persistence for a completed evaluation run."""
        run = await evaluation_service.get_run(str(run_id))
        if not run:
            raise ValueError(f"Run {run_id} not found")

        current_score = float(run.get("overall_score") or 0.0)
        project_id = run.get("project_id")
        dataset_version_id = run.get("dataset_version_id")

        # 1. Fetch historical completed runs for this project/dataset
        all_runs = await evaluation_service.list_runs(project_id=UUID(str(project_id)) if project_id else None)
        past_runs = [
            r for r in all_runs
            if r.get("id") != str(run_id)
            and r.get("status") == "COMPLETED"
            and r.get("overall_score") is not None
        ]

        # Sort chronologically
        past_runs.sort(key=lambda r: str(r.get("created_at", "")))
        history_scores = [float(r["overall_score"]) for r in past_runs]

        baseline_run = past_runs[-1] if past_runs else None
        baseline_score = float(baseline_run["overall_score"]) if baseline_run else None

        # 2. Compute SPC metrics
        spc_metrics = evaluate_spc_rules(current_score, history_scores)

        # 3. Fetch granular results for current run
        results = await evaluation_service.get_run_results(str(run_id))

        # 4. Perform Root Cause Analysis
        rca_result = analyze_root_cause(
            current_run=run,
            baseline_run=baseline_run,
            current_results=results
        )

        # 5. Generate Markdown and JSON Evaluation Report
        report_output = generate_evaluation_report(
            run=run,
            baseline_run=baseline_run,
            results=results,
            spc_metrics=spc_metrics,
            rca_result=rca_result
        )

        # 6. If Regression Detected, persist regression event
        if report_output.is_regression:
            delta = round(current_score - (baseline_score or current_score), 4)
            event_id = uuid4()
            event_record = {
                "id": str(event_id),
                "project_id": str(project_id),
                "evaluation_run_id": str(run_id),
                "baseline_run_id": str(baseline_run["id"]) if baseline_run else None,
                "regression_type": "SCORE_DROP",
                "severity": report_output.severity,
                "baseline_score": baseline_score,
                "current_score": current_score,
                "score_delta": delta,
                "root_cause_analysis": rca_result.model_dump(),
                "acknowledged": False,
                "created_at": datetime.now(timezone.utc).isoformat()
            }
            _MEM_REGRESSION_EVENTS[str(event_id)] = event_record

            if db_manager.pg_pool:
                try:
                    async with db_manager.pg_pool.acquire() as conn:
                        await conn.execute("""
                            INSERT INTO regression.regression_events (
                                id, project_id, evaluation_run_id, baseline_run_id,
                                regression_type, severity, baseline_score, current_score,
                                score_delta, root_cause_analysis
                            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb);
                        """, event_id, UUID(str(project_id)), run_id,
                        UUID(str(baseline_run["id"])) if baseline_run else None,
                        "SCORE_DROP", report_output.severity, baseline_score, current_score,
                        delta, json.dumps(rca_result.model_dump()))

                        # Mark evaluation_runs.is_regression = true
                        await conn.execute("""
                            UPDATE evaluation.evaluation_runs SET is_regression = true WHERE id = $1;
                        """, run_id)
                except Exception as e:
                    logger.error(f"Error saving regression event to DB: {e}")

            # FR-16: Dispatch outbound webhook/Slack notifications
            try:
                await notification_service.dispatch_regression_alert(
                    regression_event=event_record,
                    project_id=UUID(str(project_id)),
                )
            except Exception as e:
                logger.error(f"Error dispatching regression notification: {e}")

        # 7. Persist Evaluation Report
        report_id = uuid4()
        _MEM_EVALUATION_REPORTS[str(run_id)] = {
            "id": str(report_id),
            "evaluation_run_id": str(run_id),
            "summary": report_output.summary_json,
            "report_markdown": report_output.report_markdown,
            "generated_at": datetime.now(timezone.utc).isoformat()
        }

        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    await conn.execute("""
                        INSERT INTO regression.evaluation_reports (
                            id, evaluation_run_id, summary, report_markdown
                        ) VALUES ($1, $2, $3::jsonb, $4)
                        ON CONFLICT (evaluation_run_id) DO UPDATE SET
                            summary = EXCLUDED.summary,
                            report_markdown = EXCLUDED.report_markdown,
                            generated_at = now();
                    """, report_id, run_id, json.dumps(report_output.summary_json), report_output.report_markdown)
            except Exception as e:
                logger.error(f"Error saving evaluation report to DB: {e}")

        return report_output

    async def list_regressions(
        self,
        project_id: Optional[UUID] = None,
        severity: Optional[str] = None,
        acknowledged: Optional[bool] = None
    ) -> List[Dict[str, Any]]:
        """Lists regression alerts."""
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    query = "SELECT * FROM regression.regression_events WHERE 1=1"
                    args = []
                    idx = 1
                    if project_id:
                        query += f" AND project_id = ${idx}"
                        args.append(project_id)
                        idx += 1
                    if severity:
                        query += f" AND severity = ${idx}"
                        args.append(severity.upper())
                        idx += 1
                    if acknowledged is not None:
                        query += f" AND acknowledged = ${idx}"
                        args.append(acknowledged)
                        idx += 1
                    query += " ORDER BY created_at DESC;"
                    rows = await conn.fetch(query, *args)
                    return [dict(r) for r in rows]
            except Exception as e:
                logger.error(f"Error listing regressions: {e}")

        results = list(_MEM_REGRESSION_EVENTS.values())
        if project_id:
            results = [r for r in results if r.get("project_id") == str(project_id)]
        if severity:
            results = [r for r in results if r.get("severity") == severity.upper()]
        if acknowledged is not None:
            results = [r for r in results if r.get("acknowledged") == acknowledged]
        return results

    async def acknowledge_regression(self, event_id: str, acknowledged_by: Optional[UUID] = None) -> Optional[Dict[str, Any]]:
        """Acknowledges a regression event."""
        now = datetime.now(timezone.utc)
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    row = await conn.fetchrow("""
                        UPDATE regression.regression_events SET
                            acknowledged = true,
                            acknowledged_by = $1,
                            acknowledged_at = $2
                        WHERE id = $3
                        RETURNING *;
                    """, acknowledged_by, now, UUID(event_id))
                    if row:
                        return dict(row)
            except Exception as e:
                logger.error(f"Error acknowledging regression event: {e}")

        event = _MEM_REGRESSION_EVENTS.get(event_id)
        if event:
            event["acknowledged"] = True
            event["acknowledged_at"] = now.isoformat()
            event["acknowledged_by"] = str(acknowledged_by) if acknowledged_by else None
        return event

    async def get_report(self, run_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves evaluation report summary and Markdown for a run."""
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    row = await conn.fetchrow("""
                        SELECT * FROM regression.evaluation_reports WHERE evaluation_run_id = $1;
                    """, UUID(run_id))
                    if row:
                        return dict(row)
            except Exception as e:
                logger.error(f"Error fetching evaluation report: {e}")

        return _MEM_EVALUATION_REPORTS.get(run_id)


regression_service = RegressionService()

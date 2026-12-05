import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

from traject_regression import (
    EvaluationReportOutput,
    analyze_root_cause,
    collect_case_score_map,
    collect_case_scores,
    compare_runs,
    compute_spc_limits,
    decide_alert,
    evaluate_spc_rules,
    generate_csv_report,
    generate_evaluation_report,
    paired_comparison,
    pool_case_score_maps,
)
from traject_schemas.serialization import json_dumps, json_loads

from api.core.database import db_manager
from api.core.metrics import regression_count
from api.services.evaluation_service import evaluation_service
from api.services.notification_service import notification_service
from api.services.project_service import project_service
from api.services.storage_service import storage_service

logger = logging.getLogger("traject.services.regression")

# In-memory fallback stores
_MEM_REGRESSION_EVENTS: Dict[str, Dict[str, Any]] = {}
_MEM_EVALUATION_REPORTS: Dict[str, List[Dict[str, Any]]] = {}

# The metric the composite run score represents, recorded on every event.
METRIC_NAME = "composite_score"

# `report_type` recorded on every generated artifact (DATABASE_DESIGN.md §5).
REPORT_TYPE = "regression_summary"

# The SPC module grades severity as CRITICAL / WARNING / INFO, but the
# `regression.severity` domain in DATABASE_DESIGN.md §5 is
# LOW / MEDIUM / HIGH / CRITICAL — and the FR-16 dispatcher ranks severities
# against that same domain. Translate once, here, at the persistence boundary.
_SPC_SEVERITY_MAP = {
    "CRITICAL": "CRITICAL",
    "WARNING": "MEDIUM",
    "INFO": "LOW",
}


def map_spc_severity(spc_severity: str) -> str:
    """Maps an SPC severity label onto the `regression.severity` domain."""
    return _SPC_SEVERITY_MAP.get(str(spc_severity).upper(), "LOW")


def derive_detection_method(spc_metrics: Any, delta: float) -> str:
    """Names the rule that actually fired, for `regression_events.detection_method`."""
    rules = " ".join(spc_metrics.triggered_rules).lower()
    if "lower control limit" in rules:
        return "shewhart_3sigma"
    if "2-sigma" in rules:
        return "shewhart_2sigma"
    if "western electric" in rules:
        return "western_electric"
    return "threshold"


class RegressionService:
    async def analyze_and_report_run(self, run_id: UUID) -> EvaluationReportOutput:
        """Executes SPC regression detection, RCA attribution, and report persistence for a completed evaluation run."""
        run = await evaluation_service.get_run(str(run_id))
        if not run:
            raise ValueError(f"Run {run_id} not found")

        current_score = float(run["overall_score"]) if run.get("overall_score") is not None else None
        project_id = run.get("project_id")

        # 1. Fetch historical completed runs for this project/dataset.
        # `id` comes back as a uuid.UUID from asyncpg and as a str from the
        # in-memory fallback store, so both sides are normalised before
        # comparing — otherwise the candidate run stays in its own baseline
        # history and is compared against itself.
        all_runs = await evaluation_service.list_runs(project_id=UUID(str(project_id)) if project_id else None)
        past_runs = [
            r for r in all_runs
            if str(r.get("id")) != str(run_id)
            and str(r.get("project_id")) == str(project_id)
            and str(r.get("dataset_version_id")) == str(run.get("dataset_version_id"))
            and str(r.get("status")) == "COMPLETED"
            and r.get("overall_score") is not None
            and str(r.get("completed_at") or r.get("created_at"))
            <= str(run.get("completed_at") or run.get("created_at"))
        ]

        # Sort chronologically; exclude regressed runs from SPC control limits so
        # prior regressions do not poison the healthy baseline window.
        past_runs.sort(key=lambda r: str(r.get("completed_at") or r.get("created_at")))
        healthy_past_runs = [r for r in past_runs if not r.get("is_regression")]
        history_scores = [float(r["overall_score"]) for r in healthy_past_runs]

        baseline_run = None
        if run.get("baseline_run_id"):
            explicit_baseline = await evaluation_service.get_run(str(run["baseline_run_id"]))
            if (
                explicit_baseline
                and str(explicit_baseline.get("id")) != str(run_id)
                and str(explicit_baseline.get("status")) == "COMPLETED"
                and explicit_baseline.get("overall_score") is not None
            ):
                baseline_run = explicit_baseline
        if baseline_run is None:
            pinned_baselines = [r for r in healthy_past_runs if str(r.get("run_type")) == "BASELINE"]
            if pinned_baselines:
                baseline_run = pinned_baselines[-1]
            elif healthy_past_runs:
                baseline_run = healthy_past_runs[-1]
            elif past_runs:
                baseline_run = past_runs[-1]
        baseline_score = float(baseline_run["overall_score"]) if baseline_run else None

        # 2. Compute SPC metrics
        spc_metrics = evaluate_spc_rules(
            current_score if current_score is not None else 0.0,
            history_scores if current_score is not None else [],
        )

        # 3. Fetch granular results for current run
        results = await evaluation_service.get_run_results(str(run_id))

        # 3b. Statistical comparison against pooled per-case baseline results
        # (SYSTEM_DESIGN §12: bootstrap confidence intervals, pass-rate
        # comparison, and both statistical and practical significance).
        candidate_score_map = collect_case_score_map(results)
        candidate_case_scores = list(candidate_score_map.values())
        pinned_baselines = [r for r in healthy_past_runs if str(r.get("run_type")) == "BASELINE"]
        if len(pinned_baselines) >= 2:
            pooled_baseline_runs = pinned_baselines[-30:]
        elif baseline_run is not None and run.get("baseline_run_id"):
            pooled_baseline_runs = [baseline_run]
        elif healthy_past_runs:
            pooled_baseline_runs = healthy_past_runs[-30:]
        elif baseline_run is not None:
            pooled_baseline_runs = [baseline_run]
        else:
            pooled_baseline_runs = []

        pooled_results_lists = await asyncio.gather(
            *(evaluation_service.get_run_results(str(br["id"])) for br in pooled_baseline_runs)
        ) if pooled_baseline_runs else []
        baseline_results = pooled_results_lists[-1] if pooled_results_lists else []
        baseline_maps = [collect_case_score_map(res_list) for res_list in pooled_results_lists]
        baseline_score_map = pool_case_score_maps(baseline_maps)
        pooled_baseline_case_scores = [s for m in baseline_maps for s in m.values()]
        comparison = compare_runs(
            baseline_scores=pooled_baseline_case_scores,
            candidate_scores=candidate_case_scores,
            metric_name=METRIC_NAME,
        )
        paired_comp = paired_comparison(
            baseline_by_case=baseline_score_map,
            candidate_by_case=candidate_score_map,
            min_effect_size=0.025,
        )
        alert_fired = decide_alert(spc_metrics, paired_comp, min_effect_size=0.025)

        # 4. Perform Root Cause Analysis only when a regression is detected
        rca_result = analyze_root_cause(
            current_run=run,
            baseline_run=baseline_run,
            current_results=results,
            baseline_results=baseline_results,
            agent_version_current=await project_service.get_agent_version(run["agent_version_id"]),
            agent_version_baseline=(
                await project_service.get_agent_version(baseline_run["agent_version_id"])
                if baseline_run else None
            ),
            is_regression=alert_fired,
        )

        # 5. Generate Markdown and JSON Evaluation Report
        report_output = generate_evaluation_report(
            run=run,
            baseline_run=baseline_run,
            results=results,
            spc_metrics=spc_metrics,
            rca_result=rca_result,
            is_regression_override=alert_fired,
        )

        # 6. If Regression Detected, persist regression event
        if report_output.is_regression:
            delta = round(current_score - baseline_score, 4) if baseline_score is not None else 0.0
            relative_delta = (
                round(delta / baseline_score, 4)
                if baseline_score not in (None, 0)
                else None
            )
            severity = map_spc_severity(report_output.severity)
            detection_method = derive_detection_method(spc_metrics, delta)
            if comparison.p_value is not None and comparison.is_statistically_significant:
                detection_method = f"{detection_method}+welch_t_test"
            message = (
                f"{METRIC_NAME} fell from {baseline_score:.4f} to {current_score:.4f} "
                f"({delta:+.4f})" if baseline_score is not None
                else f"{METRIC_NAME} at {current_score:.4f} with no prior baseline"
            )
            if spc_metrics.triggered_rules:
                message += " | " + "; ".join(spc_metrics.triggered_rules)
            significance = []
            if comparison.is_statistically_significant:
                significance.append(
                    f"statistically significant (p={comparison.p_value})"
                    if comparison.p_value is not None
                    else "statistically significant (bootstrap CI excludes 0)"
                )
            if comparison.is_practically_significant:
                significance.append(
                    f"practically significant (Cohen's d={comparison.effect_size})"
                    if comparison.effect_size is not None
                    else f"practically significant (mean delta {comparison.mean_delta:+.4f}; "
                         f"Cohen's d undefined — zero within-group spread)"
                )
            if significance:
                message += " | " + "; ".join(significance)

            if db_manager.pg_pool:
                async with db_manager.pg_pool.acquire() as conn:
                    existing = await conn.fetchrow(
                        "SELECT * FROM regression.regression_events WHERE evaluation_run_id = $1 LIMIT 1;",
                        run_id,
                    )
                    if existing:
                        return {k: str(v) if isinstance(v, UUID) else v for k, v in dict(existing).items()}

            event_id = uuid4()
            event_record = {
                "id": str(event_id),
                "project_id": str(project_id),
                "evaluation_run_id": str(run_id),
                "baseline_run_id": str(baseline_run["id"]) if baseline_run else None,
                "regression_type": "SCORE_DROP",
                "severity": severity,
                "baseline_score": baseline_score,
                "current_score": current_score,
                "score_delta": delta,
                "metric_name": METRIC_NAME,
                "absolute_delta": delta,
                "relative_delta": relative_delta,
                "effect_size": comparison.effect_size,
                "p_value": comparison.p_value,
                "confidence_lower": (
                    comparison.mean_delta_ci.lower if comparison.mean_delta_ci else spc_metrics.lcl
                ),
                "confidence_upper": (
                    comparison.mean_delta_ci.upper if comparison.mean_delta_ci else spc_metrics.ucl
                ),
                "detection_method": detection_method,
                "message": message,
                "root_cause_analysis": rca_result.model_dump(),
                "acknowledged": False,
                "created_at": datetime.now(timezone.utc).isoformat()
            }
            if db_manager.pg_pool:
                async with db_manager.pg_pool.acquire() as conn:
                    await conn.execute("""
                        INSERT INTO regression.regression_events (
                            id, project_id, evaluation_run_id, baseline_run_id,
                            regression_type, severity, baseline_score, current_score,
                            score_delta, root_cause_analysis,
                            metric_name, absolute_delta, relative_delta,
                            effect_size, p_value,
                            confidence_lower, confidence_upper, detection_method, message
                        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb,
                                  $11, $12, $13, $14, $15, $16, $17, $18, $19);
                    """, event_id, UUID(str(project_id)), run_id,
                    UUID(str(baseline_run["id"])) if baseline_run else None,
                    "SCORE_DROP", severity, baseline_score, current_score,
                    delta, rca_result.model_dump(),
                    METRIC_NAME, delta, relative_delta,
                    event_record["effect_size"], event_record["p_value"],
                    event_record["confidence_lower"], event_record["confidence_upper"],
                    detection_method, message)

                    # Mark evaluation_runs.is_regression = true
                    await conn.execute("""
                        UPDATE evaluation.evaluation_runs SET is_regression = true WHERE id = $1;
                    """, run_id)
            else:
                _MEM_REGRESSION_EVENTS[str(event_id)] = event_record
                run["is_regression"] = True

            regression_count.labels(severity=severity).inc()
            logger.warning(
                "Regression detected",
                extra={
                    "project_id": str(project_id),
                    "run_id": str(run_id),
                    "baseline_run_id": str(baseline_run["id"]) if baseline_run else None,
                    "severity": severity,
                    "score_delta": delta,
                    "detection_method": detection_method,
                },
            )

            # FR-16: Dispatch outbound webhook/Slack notifications
            try:
                await notification_service.dispatch_regression_alert(
                    regression_event=event_record,
                    project_id=UUID(str(project_id)),
                )
            except Exception as e:
                logger.error(f"Error dispatching regression notification: {e}")

        report_output.summary_json["statistics"] = comparison.model_dump()

        # 7. Persist the report artifacts to object storage and record pointers.
        await self._persist_report(run_id, report_output, report_csv=generate_csv_report(results))

        return report_output

    async def _persist_report(
        self,
        run_id: UUID,
        report_output: EvaluationReportOutput,
        report_csv: str = "",
    ) -> List[Dict[str, Any]]:
        """Writes report artifacts to object storage and records pointer rows.

        DATABASE_DESIGN.md §5 keeps the report body in object storage and stores
        only `report_type` / `storage_key` / `format` in Postgres, so one row is
        written per emitted format.
        """
        artifacts = [
            ("json", json_dumps(report_output.summary_json)),
            ("md", report_output.report_markdown or ""),
            ("csv", report_csv or ""),
        ]

        written: List[Dict[str, Any]] = []
        for fmt, body in artifacts:
            key = storage_service.report_key(str(run_id), fmt)
            stored_key = storage_service.put_object(key, body, fmt)
            if stored_key is None:
                logger.error(
                    f"Report artifact '{key}' could not be written to object storage; "
                    f"no pointer row will be recorded for format '{fmt}'"
                )
                continue
            written.append({
                "id": str(uuid4()),
                "evaluation_run_id": str(run_id),
                "report_type": REPORT_TYPE,
                "storage_key": stored_key,
                "format": fmt,
                "generated_at": datetime.now(timezone.utc).isoformat(),
            })

        if db_manager.pg_pool and written:
            async with db_manager.pg_pool.acquire() as conn:
                for row in written:
                    await conn.execute("""
                        INSERT INTO regression.evaluation_reports (
                            id, evaluation_run_id, report_type, storage_key, format
                        ) VALUES ($1, $2, $3, $4, $5)
                        ON CONFLICT (evaluation_run_id, format) DO UPDATE SET
                            report_type = EXCLUDED.report_type,
                            storage_key = EXCLUDED.storage_key,
                            generated_at = now();
                    """, UUID(row["id"]), run_id, row["report_type"],
                    row["storage_key"], row["format"])
        elif written:
            _MEM_EVALUATION_REPORTS[str(run_id)] = written

        return written

    async def list_regressions(
        self,
        project_id: Optional[UUID] = None,
        severity: Optional[str] = None,
        acknowledged: Optional[bool] = None,
        workspace_ids: Optional[List[UUID]] = None,
    ) -> List[Dict[str, Any]]:
        """Lists regression alerts."""
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                query = (
                    "SELECT r.* FROM regression.regression_events r "
                    "JOIN core.projects p ON p.id = r.project_id WHERE 1=1"
                )
                args: List[Any] = []
                idx = 1
                if workspace_ids is not None:
                    query += f" AND p.workspace_id = ANY(${idx}::uuid[])"
                    args.append(workspace_ids)
                    idx += 1
                if project_id:
                    query += f" AND r.project_id = ${idx}"
                    args.append(project_id)
                    idx += 1
                if severity:
                    query += f" AND r.severity = ${idx}"
                    args.append(severity.upper())
                    idx += 1
                if acknowledged is not None:
                    query += f" AND r.acknowledged = ${idx}"
                    args.append(acknowledged)
                    idx += 1
                query += " ORDER BY r.created_at DESC;"
                rows = await conn.fetch(query, *args)
                return [dict(r) for r in rows]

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
            async with db_manager.pg_pool.acquire() as conn:
                row = await conn.fetchrow("""
                    UPDATE regression.regression_events SET
                        acknowledged = true,
                        acknowledged_by = $1,
                        acknowledged_at = $2
                    WHERE id = $3
                    RETURNING *;
                """, acknowledged_by, now, UUID(event_id))
                return dict(row) if row else None

        event = _MEM_REGRESSION_EVENTS.get(event_id)
        if event:
            event["acknowledged"] = True
            event["acknowledged_at"] = now.isoformat()
            event["acknowledged_by"] = str(acknowledged_by) if acknowledged_by else None
        return event

    async def get_report(self, run_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves a run's report: pointer rows from Postgres, bodies from object storage."""
        pointers: List[Dict[str, Any]] = []
        if db_manager.pg_pool:
            async with db_manager.pg_pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT * FROM regression.evaluation_reports
                    WHERE evaluation_run_id = $1
                    ORDER BY format;
                """, UUID(run_id))
                pointers = [dict(r) for r in rows]
        else:
            pointers = _MEM_EVALUATION_REPORTS.get(run_id) or []

        if not pointers:
            return None

        artifacts: Dict[str, Any] = {}
        for pointer in pointers:
            fmt = pointer.get("format")
            key = pointer.get("storage_key")
            if not key:
                continue
            body = storage_service.get_object(key)
            if body is None:
                continue
            artifacts[fmt] = json_loads(body) if fmt == "json" else body

        return {
            "evaluation_run_id": run_id,
            "artifacts": [
                {
                    "report_type": p.get("report_type"),
                    "storage_key": p.get("storage_key"),
                    "format": p.get("format"),
                    "generated_at": str(p.get("generated_at")),
                }
                for p in pointers
            ],
            "summary": artifacts.get("json"),
            "report_markdown": artifacts.get("md"),
            "report_csv": artifacts.get("csv"),
        }

    async def compare_evaluation_runs(
        self,
        baseline_run_id: UUID,
        candidate_run_id: UUID,
        metric_name: str = METRIC_NAME,
    ) -> Dict[str, Any]:
        """Compares two evaluation runs statistically and returns per-case diffs."""
        baseline_run, candidate_run, baseline_results, candidate_results = await asyncio.gather(
            evaluation_service.get_run(str(baseline_run_id)),
            evaluation_service.get_run(str(candidate_run_id)),
            evaluation_service.get_run_results(str(baseline_run_id)),
            evaluation_service.get_run_results(str(candidate_run_id)),
        )
        if not baseline_run:
            raise ValueError(f"Baseline run '{baseline_run_id}' not found")
        if not candidate_run:
            raise ValueError(f"Candidate run '{candidate_run_id}' not found")

        comparison = compare_runs(
            baseline_scores=collect_case_scores(baseline_results),
            candidate_scores=collect_case_scores(candidate_results),
            metric_name=metric_name,
        )

        # Build per-case comparison rows for the dashboard
        base_by_case: Dict[str, Dict[str, Any]] = {}
        for r in baseline_results:
            ck = str(r.get("case_key") or r.get("dataset_case_id") or "")
            if ck:
                base_by_case.setdefault(ck, {"scores": [], "results": []})
                if r.get("score") is not None and r.get("status") != "SKIPPED":
                    base_by_case[ck]["scores"].append(float(r["score"]))
                base_by_case[ck]["results"].append(r)

        cand_by_case: Dict[str, Dict[str, Any]] = {}
        for r in candidate_results:
            ck = str(r.get("case_key") or r.get("dataset_case_id") or "")
            if ck:
                cand_by_case.setdefault(ck, {"scores": [], "results": []})
                if r.get("score") is not None and r.get("status") != "SKIPPED":
                    cand_by_case[ck]["scores"].append(float(r["score"]))
                cand_by_case[ck]["results"].append(r)

        case_diffs = []
        for ck in sorted(set(base_by_case.keys()) | set(cand_by_case.keys())):
            b_scores = collect_case_scores(base_by_case.get(ck, {}).get("results", []))
            c_scores = collect_case_scores(cand_by_case.get(ck, {}).get("results", []))
            b_score = round(b_scores[0], 4) if b_scores else None
            c_score = round(c_scores[0], 4) if c_scores else None
            delta = (
                round(c_score - b_score, 4)
                if b_score is not None and c_score is not None else None
            )
            evidence = [
                ev
                for r in cand_by_case.get(ck, {}).get("results", [])
                for ev in (r.get("evidence") or [])
            ]
            case_diffs.append({
                "case_key": ck,
                "baseline_score": b_score,
                "candidate_score": c_score,
                "score_delta": delta,
                "evidence": evidence,
            })

        return {
            "baseline_run": baseline_run,
            "candidate_run": candidate_run,
            "comparison": comparison.model_dump(),
            "case_diffs": case_diffs,
        }

    async def get_score_history(
        self,
        project_id: Optional[UUID] = None,
        agent_version_id: Optional[UUID] = None,
        dataset_version_id: Optional[UUID] = None,
        limit: int = 50,
        workspace_ids: Optional[List[UUID]] = None,
    ) -> Dict[str, Any]:
        """Returns chronological completed run scores with Shewhart SPC control limits."""
        runs = await evaluation_service.list_runs(
            project_id=project_id,
            agent_version_id=agent_version_id,
            workspace_ids=workspace_ids,
        )
        completed = [
            r for r in runs
            if str(r.get("status")) == "COMPLETED"
            and r.get("overall_score") is not None
            and (dataset_version_id is None or str(r.get("dataset_version_id")) == str(dataset_version_id))
        ]
        completed.sort(key=lambda r: str(r.get("completed_at") or r.get("created_at")))
        if limit > 0:
            completed = completed[-limit:]

        scores = [float(r["overall_score"]) for r in completed]
        healthy_scores = [float(r["overall_score"]) for r in completed if not r.get("is_regression")]
        overall_spc = compute_spc_limits(healthy_scores or scores)
        points: List[Dict[str, Any]] = []
        for idx, r in enumerate(completed):
            prior_healthy = [
                float(pr["overall_score"]) for pr in completed[:idx] if not pr.get("is_regression")
            ]
            point_spc = compute_spc_limits(prior_healthy) if prior_healthy else overall_spc
            points.append({
                "run_id": str(r["id"]),
                "name": r.get("name"),
                "agent_version_id": str(r.get("agent_version_id")),
                "dataset_version_id": str(r.get("dataset_version_id")),
                "overall_score": float(r["overall_score"]),
                "is_regression": bool(r.get("is_regression", False)),
                "created_at": str(r.get("created_at")),
                "completed_at": str(r.get("completed_at")) if r.get("completed_at") else None,
                "ucl": point_spc.ucl,
                "lcl": point_spc.lcl,
                "center_line": point_spc.center_line,
                "mean": point_spc.mean,
            })

        return {
            "points": points,
            "count": len(points),
            "spc": overall_spc.model_dump(),
        }


regression_service = RegressionService()

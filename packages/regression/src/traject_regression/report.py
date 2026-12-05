import csv
import io
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from traject_regression.rca import RootCauseAnalysisResult
from traject_regression.spc import SPCMetrics


class EvaluationReportOutput(BaseModel):
    evaluation_run_id: str
    overall_score: Optional[float]
    is_regression: bool
    severity: str
    spc_metrics: SPCMetrics
    rca_result: RootCauseAnalysisResult
    summary_json: Dict[str, Any]
    report_markdown: str


def generate_evaluation_report(
    run: Dict[str, Any],
    baseline_run: Optional[Dict[str, Any]],
    results: List[Dict[str, Any]],
    spc_metrics: SPCMetrics,
    rca_result: RootCauseAnalysisResult,
    is_regression_override: Optional[bool] = None,
) -> EvaluationReportOutput:
    """Generates comprehensive structured JSON and formatted Markdown evaluation report."""
    run_id = str(run.get("id"))
    run_name = run.get("name", "Evaluation Run")
    overall_score = float(run["overall_score"]) if run.get("overall_score") is not None else None
    baseline_score = (
        float(baseline_run["overall_score"])
        if baseline_run and baseline_run.get("overall_score") is not None else None
    )
    delta = (
        round(overall_score - baseline_score, 4)
        if overall_score is not None and baseline_score is not None else None
    )
    score_label = f"{overall_score:.4f}" if overall_score is not None else "N/A"
    baseline_label = f"{baseline_score:.4f}" if baseline_score is not None else "N/A"
    skipped = [result for result in results if result.get("status") == "SKIPPED"]

    if is_regression_override is not None:
        is_regression = overall_score is not None and bool(is_regression_override)
    else:
        is_regression = overall_score is not None and (
            spc_metrics.is_out_of_control or (delta is not None and delta <= -0.05)
        )
    severity = spc_metrics.severity if is_regression else "INFO"

    # 1. Build Summary JSON
    summary_json = {
        "evaluation_run_id": run_id,
        "run_name": run_name,
        "overall_score": overall_score,
        "baseline_score": baseline_score,
        "score_delta": delta,
        "is_regression": is_regression,
        "severity": severity,
        "spc": spc_metrics.model_dump(),
        "rca": rca_result.model_dump(),
        "total_results": len(results),
        "skipped_results_count": len(skipped),
        "failing_results_count": len(rca_result.failing_cases),
        "generated_at": datetime.now(timezone.utc).isoformat()
    }

    # 2. Build Markdown Report
    status_emoji = "🚨 REGRESSION DETECTED" if is_regression else "✅ PASSED"
    sev_badge = f"**Severity**: `{severity}`" if is_regression else "**Status**: `HEALTHY`"

    md_lines = [
        f"# Traject Evaluation Report — {run_name}",
        "",
        f"**Run ID**: `{run_id}`  ",
        f"**Result**: {status_emoji} | {sev_badge}  ",
        f"**Composite Score**: `{score_label}`" + (f" (Baseline: `{baseline_label}`, Delta: `{delta:+.4f}`)" if delta is not None else ""),
        "",
        "---",
        "",
        "## 1. Executive Summary",
        "",
        "| Metric | Current Run | Baseline | Control Limits (SPC) |",
        "| :--- | :--- | :--- | :--- |",
        f"| **Overall Score** | **{score_label}** | {baseline_label} | LCL: `{spc_metrics.lcl:.4f}` / UCL: `{spc_metrics.ucl:.4f}` |",
        f"| **Mean** | `{spc_metrics.mean:.4f}` | - | StdDev: `{spc_metrics.std_dev:.4f}` |",
        f"| **Results** | `{len(results)}` | - | Failures: `{len(rca_result.failing_cases)}`, skipped: `{len(skipped)}` |",
        "",
    ]

    if spc_metrics.triggered_rules:
        md_lines.append("### 📈 SPC Control Rule Triggers")
        for rule in spc_metrics.triggered_rules:
            md_lines.append(f"- ⚠️ {rule}")
        md_lines.append("")

    md_lines.extend([
        "---",
        "",
        "## 2. Root Cause Analysis (RCA)",
        "",
        f"**Primary Attribution**: `{rca_result.primary_cause}`  ",
        "",
        "### Drift Attribution Weights",
        f"- 📝 **Prompt Drift**: `{rca_result.attribution.prompt_drift * 100:.1f}%`",
        f"- 🤖 **Model Drift**: `{rca_result.attribution.model_drift * 100:.1f}%`",
        f"- 🛠️ **Tool Interface Shift**: `{rca_result.attribution.tool_shift * 100:.1f}%`",
        f"- 📚 **Knowledge Retrieval Drift**: `{rca_result.attribution.retrieval_drift * 100:.1f}%`",
        "",
        "### Diagnostic Findings",
    ])

    if rca_result.findings:
        for finding in rca_result.findings:
            md_lines.append(f"- {finding}")
    else:
        md_lines.append("- No anomalies detected.")
    md_lines.append("")

    md_lines.append("### Actionable Recommendations")
    if rca_result.suggested_actions:
        for action in rca_result.suggested_actions:
            md_lines.append(f"1. {action}")
    else:
        md_lines.append("1. Continue monitoring performance.")
    md_lines.append("")

    md_lines.extend([
        "---",
        "",
        "## 3. Granular Test Results",
        "",
        "| Case / Session ID | Score | Status | Duration | Evidence |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ])

    scored_preview = [result for result in results if result.get("status") != "SKIPPED"][:20]
    for r in scored_preview + skipped:
        c_id = str(r.get("case_key") or r.get("dataset_case_id") or r.get("session_id") or "N/A")
        c_id = c_id.replace("|", r"\|")
        r_score = f"{float(r['score']):.4f}" if r.get("score") is not None else "N/A"
        r_status = r.get("status", "PASSED")
        dur = f"{r.get('duration_ms', 0)}ms"
        ev_count = len(r.get("evidence", []) or [])
        reason = (r.get("metadata") or {}).get("reason")
        details = "No matching session" if reason == "no_matching_session" else f"{ev_count} diffs"
        md_lines.append(f"| `{c_id}` | `{r_score}` | `{r_status}` | {dur} | {details} |")

    report_md = "\n".join(md_lines)

    return EvaluationReportOutput(
        evaluation_run_id=run_id,
        overall_score=overall_score,
        is_regression=is_regression,
        severity=severity,
        spc_metrics=spc_metrics,
        rca_result=rca_result,
        summary_json=summary_json,
        report_markdown=report_md
    )


def generate_csv_report(results: List[Dict[str, Any]]) -> str:
    """Renders per-result evaluation rows and evidence counts as CSV."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "case_key",
        "dataset_case_id",
        "session_id",
        "evaluator_version_id",
        "score",
        "status",
        "duration_ms",
        "evidence_count",
        "evidence_summary",
    ])
    for r in results:
        ev_list = r.get("evidence") or []
        ev_summary = "; ".join(
            f"{e.get('evidence_type', '')}: {e.get('message', '')}"
            for e in ev_list
            if isinstance(e, dict)
        )
        writer.writerow([
            r.get("case_key") or "",
            r.get("dataset_case_id") or "",
            r.get("session_id") or "",
            r.get("evaluator_version_id") or "",
            f"{float(r['score']):.4f}" if r.get("score") is not None else "",
            r.get("status") or "",
            r.get("duration_ms") if r.get("duration_ms") is not None else "",
            len(ev_list),
            ev_summary,
        ])
    return output.getvalue()

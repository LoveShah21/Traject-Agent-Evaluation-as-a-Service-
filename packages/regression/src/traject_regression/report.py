from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from traject_regression.rca import RootCauseAnalysisResult
from traject_regression.spc import SPCMetrics


class EvaluationReportOutput(BaseModel):
    evaluation_run_id: str
    overall_score: float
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
    rca_result: RootCauseAnalysisResult
) -> EvaluationReportOutput:
    """Generates comprehensive structured JSON and formatted Markdown evaluation report."""
    run_id = str(run.get("id"))
    run_name = run.get("name", "Evaluation Run")
    overall_score = float(run.get("overall_score") or 0.0)
    baseline_score = float(baseline_run.get("overall_score") or 0.0) if baseline_run else None
    delta = round(overall_score - baseline_score, 4) if baseline_score is not None else 0.0

    is_regression = spc_metrics.is_out_of_control or (baseline_score is not None and delta <= -0.05)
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
        "failing_results_count": len(rca_result.failing_cases),
        "generated_at": datetime.now(timezone.utc).isoformat()
    }

    # 2. Build Markdown Report
    status_emoji = "🚨 REGRESSION DETECTED" if is_regression else "✅ PASSED"
    sev_badge = f"**Severity**: `{severity}`" if is_regression else "**Status**: `HEALTHY`"

    md_lines = [
        f"# Traject Evaluation Report — {run_name}",
        f"",
        f"**Run ID**: `{run_id}`  ",
        f"**Result**: {status_emoji} | {sev_badge}  ",
        f"**Composite Score**: `{overall_score:.4f}`" + (f" (Baseline: `{baseline_score:.4f}`, Delta: `{delta:+.4f}`)" if baseline_score is not None else ""),
        f"",
        f"---",
        f"",
        f"## 1. Executive Summary",
        f"",
        f"| Metric | Current Run | Baseline | Control Limits (SPC) |",
        f"| :--- | :--- | :--- | :--- |",
        f"| **Overall Score** | **{overall_score:.4f}** | {f'{baseline_score:.4f}' if baseline_score else 'N/A'} | LCL: `{spc_metrics.lcl:.4f}` / UCL: `{spc_metrics.ucl:.4f}` |",
        f"| **Mean** | `{spc_metrics.mean:.4f}` | - | StdDev: `{spc_metrics.std_dev:.4f}` |",
        f"| **Total Cases** | `{len(results)}` | - | Failures: `{len(rca_result.failing_cases)}` |",
        f"",
    ]

    if spc_metrics.triggered_rules:
        md_lines.append("### 📈 SPC Control Rule Triggers")
        for rule in spc_metrics.triggered_rules:
            md_lines.append(f"- ⚠️ {rule}")
        md_lines.append("")

    md_lines.extend([
        f"---",
        f"",
        f"## 2. Root Cause Analysis (RCA)",
        f"",
        f"**Primary Attribution**: `{rca_result.primary_cause}`  ",
        f"",
        f"### Drift Attribution Weights",
        f"- 📝 **Prompt Drift**: `{rca_result.attribution.prompt_drift * 100:.1f}%`",
        f"- 🤖 **Model Drift**: `{rca_result.attribution.model_drift * 100:.1f}%`",
        f"- 🛠️ **Tool Interface Shift**: `{rca_result.attribution.tool_shift * 100:.1f}%`",
        f"- 📚 **Knowledge Retrieval Drift**: `{rca_result.attribution.retrieval_drift * 100:.1f}%`",
        f"",
        f"### Diagnostic Findings",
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
        f"---",
        f"",
        f"## 3. Granular Test Results",
        f"",
        f"| Case / Session ID | Score | Status | Duration | Evidence |",
        f"| :--- | :--- | :--- | :--- | :--- |",
    ])

    for r in results[:20]:  # Up to top 20
        c_id = str(r.get("dataset_case_id") or r.get("session_id", "N/A"))[:12]
        r_score = float(r.get("score", 0.0))
        r_status = r.get("status", "PASSED")
        dur = f"{r.get('duration_ms', 0)}ms"
        ev_count = len(r.get("evidence", []) or [])
        md_lines.append(f"| `{c_id}` | `{r_score:.4f}` | `{r_status}` | {dur} | {ev_count} diffs |")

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

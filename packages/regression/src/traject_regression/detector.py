from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from .rca import analyze_root_cause, RootCauseAnalysisResult
from .spc import evaluate_spc_rules, SPCMetrics


class RegressionResult(BaseModel):
    is_regression: bool
    severity: str
    baseline_score: Optional[float] = None
    current_score: float
    score_delta: float
    spc_metrics: SPCMetrics
    root_cause_analysis: RootCauseAnalysisResult


def detect_regression(
    current_run: Dict[str, Any],
    baseline_run: Optional[Dict[str, Any]],
    current_results: List[Dict[str, Any]],
    history_scores: Optional[List[float]] = None
) -> RegressionResult:
    """Unified regression detector combining SPC rule evaluation and Root Cause Analysis."""
    current_score = float(current_run.get("overall_score") or 0.0)
    baseline_score = float(baseline_run.get("overall_score") or 0.0) if baseline_run else None
    history = history_scores or ([baseline_score] if baseline_score is not None else [])

    delta = round(current_score - (baseline_score or current_score), 4)
    spc_metrics = evaluate_spc_rules(current_score, history)
    rca_result = analyze_root_cause(
        current_run=current_run,
        baseline_run=baseline_run,
        current_results=current_results
    )

    is_regression = spc_metrics.is_out_of_control or (baseline_score is not None and delta <= -0.05)
    severity = spc_metrics.severity if is_regression else "INFO"

    return RegressionResult(
        is_regression=is_regression,
        severity=severity,
        baseline_score=baseline_score,
        current_score=current_score,
        score_delta=delta,
        spc_metrics=spc_metrics,
        root_cause_analysis=rca_result
    )

"""Traject Regression Engine package."""
from .detector import RegressionResult, detect_regression
from .rca import (
    RootCauseAnalysisResult,
    RootCauseAttribution,
    analyze_root_cause,
)
from .report import (
    EvaluationReportOutput,
    generate_csv_report,
    generate_evaluation_report,
)
from .spc import (
    SPCMetrics,
    compute_spc_limits,
    decide_alert,
    evaluate_cusum,
    evaluate_ewma,
    evaluate_spc_rules,
)
from .statistics import (
    ComparisonResult,
    ConfidenceInterval,
    ScoreDistribution,
    bootstrap_delta_ci,
    bootstrap_mean_ci,
    cohens_d,
    collect_case_score_map,
    collect_case_scores,
    compare_runs,
    paired_comparison,
    pool_case_score_maps,
    summarize_scores,
    welch_p_value,
)

__all__ = [
    "SPCMetrics",
    "compute_spc_limits",
    "evaluate_cusum",
    "evaluate_ewma",
    "evaluate_spc_rules",
    "RootCauseAnalysisResult",
    "RootCauseAttribution",
    "analyze_root_cause",
    "EvaluationReportOutput",
    "generate_csv_report",
    "generate_evaluation_report",
    "detect_regression",
    "RegressionResult",
    "ComparisonResult",
    "ConfidenceInterval",
    "ScoreDistribution",
    "bootstrap_delta_ci",
    "bootstrap_mean_ci",
    "cohens_d",
    "collect_case_scores",
    "pool_case_score_maps",
    "compare_runs",
    "summarize_scores",
    "welch_p_value",
]

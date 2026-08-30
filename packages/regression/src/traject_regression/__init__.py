"""Traject Regression Engine package."""
from .spc import (
    SPCMetrics,
    compute_spc_limits,
    evaluate_spc_rules,
)
from .rca import (
    RootCauseAnalysisResult,
    RootCauseAttribution,
    analyze_root_cause,
)
from .report import (
    EvaluationReportOutput,
    generate_evaluation_report,
)
from .detector import detect_regression, RegressionResult

__all__ = [
    "SPCMetrics",
    "compute_spc_limits",
    "evaluate_spc_rules",
    "RootCauseAnalysisResult",
    "RootCauseAttribution",
    "analyze_root_cause",
    "EvaluationReportOutput",
    "generate_evaluation_report",
    "detect_regression",
    "RegressionResult",
]

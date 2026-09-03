"""Traject Regression Engine package."""
from .detector import RegressionResult, detect_regression
from .rca import (
    RootCauseAnalysisResult,
    RootCauseAttribution,
    analyze_root_cause,
)
from .report import (
    EvaluationReportOutput,
    generate_evaluation_report,
)
from .spc import (
    SPCMetrics,
    compute_spc_limits,
    evaluate_spc_rules,
)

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

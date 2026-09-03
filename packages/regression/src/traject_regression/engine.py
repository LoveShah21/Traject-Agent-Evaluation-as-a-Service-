import math
from enum import Enum
from typing import List, Optional

import numpy as np
from pydantic import BaseModel
from scipy import stats


class Severity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class RegressionResult(BaseModel):
    is_regression: bool
    metric_name: str
    severity: Severity
    baseline_value: float
    candidate_value: float
    absolute_delta: float
    relative_delta: float
    effect_size: float
    p_value: Optional[float] = None
    confidence_lower: Optional[float] = None
    confidence_upper: Optional[float] = None
    detection_method: str
    message: str


def detect_regression(
    metric_name: str,
    baseline_scores: List[float],
    candidate_scores: List[float],
    threshold: float = 0.05,
    min_sample_size: int = 5
) -> Optional[RegressionResult]:
    """Detects statistically significant and practical regressions between baseline and candidate runs."""
    if not baseline_scores or not candidate_scores:
        return None

    baseline_arr = np.array(baseline_scores, dtype=float)
    candidate_arr = np.array(candidate_scores, dtype=float)

    mean_base = float(np.mean(baseline_arr))
    mean_cand = float(np.mean(candidate_arr))
    abs_delta = mean_cand - mean_base
    rel_delta = (abs_delta / mean_base) if mean_base != 0 else 0.0

    # Calculate Cohen's d effect size
    var_base = np.var(baseline_arr, ddof=1) if len(baseline_arr) > 1 else 0.0
    var_cand = np.var(candidate_arr, ddof=1) if len(candidate_arr) > 1 else 0.0
    pooled_std = math.sqrt(((len(baseline_arr) - 1) * var_base + (len(candidate_arr) - 1) * var_cand) / max(1, (len(baseline_arr) + len(candidate_arr) - 2)))
    effect_size = (abs_delta / pooled_std) if pooled_std > 0 else 0.0

    p_value = None
    if len(baseline_arr) >= min_sample_size and len(candidate_arr) >= min_sample_size:
        try:
            _, p_val = stats.ttest_ind(baseline_arr, candidate_arr, equal_var=False)
            p_value = float(p_val)
        except Exception:
            p_value = None

    # Determine if regression occurs (performance dropped)
    is_reg = False
    severity = Severity.LOW

    if abs_delta < -threshold:
        is_reg = True
        if abs_delta < -0.25 or (p_value is not None and p_value < 0.01 and abs_delta < -0.15):
            severity = Severity.CRITICAL
        elif abs_delta < -0.15 or (p_value is not None and p_value < 0.05):
            severity = Severity.HIGH
        elif abs_delta < -0.08:
            severity = Severity.MEDIUM
        else:
            severity = Severity.LOW

    if not is_reg:
        return None

    return RegressionResult(
        is_regression=True,
        metric_name=metric_name,
        severity=severity,
        baseline_value=round(mean_base, 4),
        candidate_value=round(mean_cand, 4),
        absolute_delta=round(abs_delta, 4),
        relative_delta=round(rel_delta, 4),
        effect_size=round(effect_size, 4),
        p_value=round(p_value, 6) if p_value is not None else None,
        detection_method="welch_t_test" if p_value is not None else "threshold",
        message=f"Regression detected in {metric_name}: dropped from {mean_base:.3f} to {mean_cand:.3f} (delta: {abs_delta:.3f})"
    )

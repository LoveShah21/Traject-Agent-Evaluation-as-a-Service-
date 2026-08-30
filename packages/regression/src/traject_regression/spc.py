import math
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class SPCMetrics(BaseModel):
    mean: float
    std_dev: float
    ucl: float  # Upper Control Limit (mean + 3*std)
    lcl: float  # Lower Control Limit (max(0, mean - 3*std))
    center_line: float
    sample_size: int
    is_out_of_control: bool
    triggered_rules: List[str] = Field(default_factory=list)
    severity: str = "INFO"  # 'CRITICAL', 'WARNING', 'INFO'


def compute_spc_limits(history_scores: List[float]) -> SPCMetrics:
    """Calculates Shewhart 3-sigma Statistical Process Control limits."""
    n = len(history_scores)
    if n == 0:
        return SPCMetrics(
            mean=1.0,
            std_dev=0.0,
            ucl=1.0,
            lcl=0.0,
            center_line=1.0,
            sample_size=0,
            is_out_of_control=False
        )

    mean = sum(history_scores) / n
    if n > 1:
        variance = sum((x - mean) ** 2 for x in history_scores) / (n - 1)
        std_dev = math.sqrt(variance)
    else:
        std_dev = 0.05  # Default conservative variance for single baseline point

    ucl = min(1.0, round(mean + (3.0 * std_dev), 4))
    lcl = max(0.0, round(mean - (3.0 * std_dev), 4))

    return SPCMetrics(
        mean=round(mean, 4),
        std_dev=round(std_dev, 4),
        ucl=ucl,
        lcl=lcl,
        center_line=round(mean, 4),
        sample_size=n,
        is_out_of_control=False
    )


def evaluate_spc_rules(current_score: float, history_scores: List[float]) -> SPCMetrics:
    """Evaluates whether the current score violates Statistical Process Control rules."""
    spc = compute_spc_limits(history_scores)
    triggered_rules = []
    severity = "INFO"

    # Rule 1: Point falls below Lower Control Limit (3-sigma drop)
    if current_score < spc.lcl:
        triggered_rules.append(f"Point {current_score:.4f} fell below Lower Control Limit (LCL: {spc.lcl:.4f})")
        severity = "CRITICAL"

    # Check against 2-sigma warning boundary
    warning_limit = max(0.0, spc.mean - (2.0 * spc.std_dev))
    if current_score < warning_limit and severity != "CRITICAL":
        triggered_rules.append(f"Point {current_score:.4f} fell below 2-sigma warning limit ({warning_limit:.4f})")
        severity = "WARNING"

    # Rule 2: Consecutive decreasing trend (6 points decreasing)
    full_series = history_scores + [current_score]
    if len(full_series) >= 6:
        last_6 = full_series[-6:]
        if all(last_6[i] > last_6[i + 1] for i in range(5)):
            triggered_rules.append("Western Electric Rule: 6 consecutive points steadily decreasing")
            if severity == "INFO":
                severity = "WARNING"

    # Rule 3: 9 consecutive points on one side of center line (mean shift)
    if len(full_series) >= 9:
        last_9 = full_series[-9:]
        if all(x < spc.center_line for x in last_9):
            triggered_rules.append("Western Electric Rule: 9 consecutive points below the center line")
            if severity == "INFO":
                severity = "WARNING"

    # Absolute drop override: drop >= 0.15 is critical, >= 0.05 is warning
    if history_scores:
        last_baseline = history_scores[-1]
        delta = last_baseline - current_score
        if delta >= 0.15:
            severity = "CRITICAL"
        elif delta >= 0.05 and severity == "INFO":
            severity = "WARNING"

    spc.is_out_of_control = len(triggered_rules) > 0 or severity in ("CRITICAL", "WARNING")
    spc.triggered_rules = triggered_rules
    spc.severity = severity

    return spc

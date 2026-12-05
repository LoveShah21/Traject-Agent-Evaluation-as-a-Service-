import math
from typing import Any, Dict, List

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
    fired_rule_names: List[str] = Field(default_factory=list)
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


def evaluate_ewma(
    current_score: float,
    history_scores: List[float],
    lam: float = 0.2,
    l_factor: float = 2.7,
    min_practical_drop: float = 0.025,
) -> Dict[str, Any]:
    """Exponentially Weighted Moving Average (EWMA) lower control check."""
    if len(history_scores) < 2:
        return {"ewma": current_score, "lcl_ewma": 0.0, "is_out_of_control": False}

    mean = sum(history_scores) / len(history_scores)
    variance = sum((x - mean) ** 2 for x in history_scores) / (len(history_scores) - 1)
    sigma = max(math.sqrt(variance) if variance > 0 else 0.0, min_practical_drop / 2.0)

    z = mean
    for x in history_scores + [current_score]:
        z = lam * x + (1.0 - lam) * z

    n = len(history_scores) + 1
    factor = math.sqrt((lam / (2.0 - lam)) * (1.0 - (1.0 - lam) ** (2 * n)))
    lcl_ewma = max(0.0, mean - l_factor * sigma * factor)
    return {
        "ewma": round(z, 4),
        "lcl_ewma": round(lcl_ewma, 4),
        "is_out_of_control": z < lcl_ewma and (mean - current_score) >= min_practical_drop,
    }


def evaluate_cusum(
    current_score: float,
    history_scores: List[float],
    k_sigma: float = 0.5,
    h_sigma: float = 4.0,
    min_practical_drop: float = 0.025,
) -> Dict[str, Any]:
    """One-sided lower Cumulative Sum (CUSUM) detector for sustained mean shifts."""
    if len(history_scores) < 2:
        return {"cusum_low": 0.0, "h_limit": 0.0, "is_out_of_control": False}

    mean = sum(history_scores) / len(history_scores)
    variance = sum((x - mean) ** 2 for x in history_scores) / (len(history_scores) - 1)
    sigma = max(math.sqrt(variance) if variance > 0 else 0.0, min_practical_drop / 2.0)

    k = k_sigma * sigma
    h = h_sigma * sigma
    s_low = 0.0
    for x in history_scores + [current_score]:
        s_low = max(0.0, s_low + (mean - k) - x)

    return {
        "cusum_low": round(s_low, 4),
        "h_limit": round(h, 4),
        "is_out_of_control": s_low > h and (mean - current_score) >= min_practical_drop,
    }


def evaluate_spc_rules(
    current_score: float,
    history_scores: List[float],
    min_sample_size: int = 3,
    min_practical_drop: float = 0.025,
) -> SPCMetrics:
    """Evaluates whether the current score violates Statistical Process Control rules."""
    spc = compute_spc_limits(history_scores)
    triggered_rules: List[str] = []
    fired_rule_names: List[str] = []
    severity = "INFO"

    if len(history_scores) >= min_sample_size:
        drop_from_mean = spc.mean - current_score
        # Rule 1: Point falls below Lower Control Limit (3-sigma drop) with practical drop guard
        if current_score < spc.lcl and drop_from_mean >= min_practical_drop:
            triggered_rules.append(f"Point {current_score:.4f} fell below Lower Control Limit (LCL: {spc.lcl:.4f})")
            fired_rule_names.append("shewhart")
            severity = "CRITICAL"

        # Check against 2-sigma warning boundary
        warning_limit = max(0.0, spc.mean - (2.0 * spc.std_dev))
        if current_score < warning_limit and drop_from_mean >= min_practical_drop and severity != "CRITICAL":
            triggered_rules.append(f"Point {current_score:.4f} fell below 2-sigma warning limit ({warning_limit:.4f})")
            if "shewhart" not in fired_rule_names:
                fired_rule_names.append("shewhart")
            severity = "WARNING"

        # EWMA & CUSUM sequential detectors (catch sustained mild drops)
        ewma_res = evaluate_ewma(current_score, history_scores, min_practical_drop=min_practical_drop)
        if ewma_res["is_out_of_control"]:
            triggered_rules.append(
                f"EWMA control limit breached ({ewma_res['ewma']:.4f} < {ewma_res['lcl_ewma']:.4f})"
            )
            fired_rule_names.append("ewma")
            if severity == "INFO":
                severity = "WARNING"

        cusum_res = evaluate_cusum(current_score, history_scores, min_practical_drop=min_practical_drop)
        if cusum_res["is_out_of_control"]:
            triggered_rules.append(
                f"CUSUM downward shift detected ({cusum_res['cusum_low']:.4f} > {cusum_res['h_limit']:.4f})"
            )
            fired_rule_names.append("cusum")
            if severity == "INFO":
                severity = "WARNING"

        # Rule 2: Consecutive decreasing trend (6 points decreasing)
        full_series = history_scores + [current_score]
        if len(full_series) >= 6:
            last_6 = full_series[-6:]
            if all(last_6[i] > last_6[i + 1] for i in range(5)):
                triggered_rules.append("Western Electric Rule: 6 consecutive points steadily decreasing")
                fired_rule_names.append("western_electric")
                if severity == "INFO":
                    severity = "WARNING"

        # Rule 3: 9 consecutive points on one side of center line (mean shift)
        if len(full_series) >= 9:
            last_9 = full_series[-9:]
            if all(x < spc.center_line for x in last_9):
                triggered_rules.append("Western Electric Rule: 9 consecutive points below the center line")
                if "western_electric" not in fired_rule_names:
                    fired_rule_names.append("western_electric")
                if severity == "INFO":
                    severity = "WARNING"

        # Absolute drop override when minimum baseline size is met: drop >= 0.15 is critical, >= 0.05 is warning
        last_baseline = history_scores[-1]
        delta = last_baseline - current_score
        if delta >= 0.15:
            severity = "CRITICAL"
            fired_rule_names.append("threshold")
        elif delta >= 0.05 and severity == "INFO":
            severity = "WARNING"
            fired_rule_names.append("threshold")
    elif history_scores:
        # Even before min_sample_size is reached, flag an immediate >= 0.50 collapse
        delta = history_scores[-1] - current_score
        if delta >= 0.50:
            triggered_rules.append(f"Severe score collapse of {delta:.4f} detected")
            fired_rule_names.append("threshold")
            severity = "CRITICAL"

    spc.is_out_of_control = len(triggered_rules) > 0 or severity in ("CRITICAL", "WARNING")
    spc.triggered_rules = triggered_rules
    spc.fired_rule_names = fired_rule_names
    spc.severity = severity

    return spc


def decide_alert(
    spc_metrics: SPCMetrics,
    paired: Dict[str, Any],
    min_effect_size: float = 0.025,
    consecutive_drops: int = 1,
    required_consecutive: int = 1,
) -> bool:
    """Combines SPC control signals with paired statistical significance and minimum effect size."""
    if consecutive_drops < required_consecutive:
        return False
    matched = int(paired.get("matched_cases", 0))
    if matched >= 2:
        # Require BOTH paired statistical significance AND minimum practical effect size,
        # plus at least one SPC/threshold signal (or an unmistakable >= 2*min_effect_size drop).
        stat_ok = bool(paired.get("is_statistically_significant"))
        prac_ok = float(paired.get("mean_delta", 0.0)) <= -abs(min_effect_size)
        return stat_ok and prac_ok and (
            spc_metrics.is_out_of_control or float(paired.get("mean_delta", 0.0)) <= -(2.0 * abs(min_effect_size))
        )
    return bool(spc_metrics.is_out_of_control)

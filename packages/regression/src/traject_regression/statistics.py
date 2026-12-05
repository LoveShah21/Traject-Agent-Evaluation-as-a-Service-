"""Statistical comparison of a candidate run against its baseline.

SYSTEM_DESIGN.md §12 asks for "mean/median delta with bootstrap confidence
intervals; pass-rate comparison; ... The system should report both statistical
and practical significance." This module supplies the aggregation side of that
(and of PRD FR-09's "distributions and confidence intervals"); `spc.py` supplies
the control-chart side.
"""
import math
import warnings
from typing import List, Optional, Sequence

import numpy as np
from pydantic import BaseModel, Field

# Resamples for the bootstrap. 2000 is enough for a stable 95% percentile
# interval on the case counts an evaluation run produces, and stays fast.
DEFAULT_BOOTSTRAP_RESAMPLES = 2000
DEFAULT_CONFIDENCE = 0.95

# Fixed seed so a run's reported interval is reproducible — an evaluation
# platform that reports a different confidence interval each time it is asked
# is not auditable (FR-14).
_RNG_SEED = 20260903


class ConfidenceInterval(BaseModel):
    """A bootstrap percentile interval around a statistic."""
    statistic: float
    lower: float
    upper: float
    confidence: float = DEFAULT_CONFIDENCE
    resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES
    method: str = "bootstrap_percentile"


class ScoreDistribution(BaseModel):
    """Per-run distribution summary (PRD FR-09)."""
    count: int
    mean: float
    median: float
    std_dev: float
    minimum: float
    maximum: float
    p25: float
    p75: float
    pass_rate: float = Field(
        ..., description="Fraction of cases scoring at or above the pass threshold"
    )


class ComparisonResult(BaseModel):
    """Baseline vs candidate, with both statistical and practical significance."""
    metric_name: str
    baseline: ScoreDistribution
    candidate: ScoreDistribution
    mean_delta: float
    median_delta: float
    relative_delta: Optional[float]
    pass_rate_delta: float
    effect_size: Optional[float] = Field(
        None, description="Cohen's d; None when the pooled standard deviation is zero"
    )
    p_value: Optional[float] = None
    nonparametric_p_value: Optional[float] = None
    mean_delta_ci: Optional[ConfidenceInterval] = None
    candidate_mean_ci: Optional[ConfidenceInterval] = None
    is_statistically_significant: bool = False
    is_practically_significant: bool = False
    method: str = "bootstrap+welch_t"


def summarize_scores(scores: Sequence[float], pass_threshold: float = 0.7) -> ScoreDistribution:
    """Summarises a run's per-case scores."""
    if not scores:
        return ScoreDistribution(
            count=0, mean=0.0, median=0.0, std_dev=0.0,
            minimum=0.0, maximum=0.0, p25=0.0, p75=0.0, pass_rate=0.0,
        )
    arr = np.asarray(list(scores), dtype=float)
    return ScoreDistribution(
        count=int(arr.size),
        mean=round(float(np.mean(arr)), 6),
        median=round(float(np.median(arr)), 6),
        std_dev=round(float(np.std(arr, ddof=1)) if arr.size > 1 else 0.0, 6),
        minimum=round(float(np.min(arr)), 6),
        maximum=round(float(np.max(arr)), 6),
        p25=round(float(np.percentile(arr, 25)), 6),
        p75=round(float(np.percentile(arr, 75)), 6),
        pass_rate=round(float(np.mean(arr >= pass_threshold)), 6),
    )


def bootstrap_mean_ci(
    scores: Sequence[float],
    confidence: float = DEFAULT_CONFIDENCE,
    resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
) -> Optional[ConfidenceInterval]:
    """Bootstrap percentile interval for the mean of `scores`."""
    arr = np.asarray(list(scores), dtype=float)
    if arr.size == 0:
        return None
    if arr.size == 1:
        # A single observation carries no sampling information; report the point
        # rather than inventing an interval.
        value = round(float(arr[0]), 6)
        return ConfidenceInterval(
            statistic=value, lower=value, upper=value,
            confidence=confidence, resamples=0, method="single_observation",
        )

    rng = np.random.default_rng(_RNG_SEED)
    draws = rng.choice(arr, size=(resamples, arr.size), replace=True).mean(axis=1)
    alpha = (1.0 - confidence) / 2.0
    return ConfidenceInterval(
        statistic=round(float(np.mean(arr)), 6),
        lower=round(float(np.percentile(draws, 100 * alpha)), 6),
        upper=round(float(np.percentile(draws, 100 * (1 - alpha))), 6),
        confidence=confidence,
        resamples=resamples,
    )


def bootstrap_delta_ci(
    baseline: Sequence[float],
    candidate: Sequence[float],
    confidence: float = DEFAULT_CONFIDENCE,
    resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
) -> Optional[ConfidenceInterval]:
    """Bootstrap interval for `mean(candidate) - mean(baseline)`.

    An interval that excludes zero is the practical read on "did this really
    move", independent of the p-value.
    """
    base = np.asarray(list(baseline), dtype=float)
    cand = np.asarray(list(candidate), dtype=float)
    if base.size == 0 or cand.size == 0:
        return None

    observed = float(np.mean(cand) - np.mean(base))
    if base.size == 1 and cand.size == 1:
        value = round(observed, 6)
        return ConfidenceInterval(
            statistic=value, lower=value, upper=value,
            confidence=confidence, resamples=0, method="single_observation",
        )

    rng = np.random.default_rng(_RNG_SEED)
    base_means = rng.choice(base, size=(resamples, base.size), replace=True).mean(axis=1)
    cand_means = rng.choice(cand, size=(resamples, cand.size), replace=True).mean(axis=1)
    draws = cand_means - base_means
    alpha = (1.0 - confidence) / 2.0
    return ConfidenceInterval(
        statistic=round(observed, 6),
        lower=round(float(np.percentile(draws, 100 * alpha)), 6),
        upper=round(float(np.percentile(draws, 100 * (1 - alpha))), 6),
        confidence=confidence,
        resamples=resamples,
    )


def cohens_d(baseline: Sequence[float], candidate: Sequence[float]) -> Optional[float]:
    """Standardised mean difference, the practical-significance measure.

    Returns None when it is undefined — no data, or zero pooled spread. A zero
    pooled standard deviation with different means is an *infinite* standardised
    difference, so returning 0.0 there would read as "no effect", which is the
    opposite of the truth.
    """
    base = np.asarray(list(baseline), dtype=float)
    cand = np.asarray(list(candidate), dtype=float)
    if base.size == 0 or cand.size == 0:
        return None
    var_base = float(np.var(base, ddof=1)) if base.size > 1 else 0.0
    var_cand = float(np.var(cand, ddof=1)) if cand.size > 1 else 0.0
    denominator = max(1, base.size + cand.size - 2)
    pooled = math.sqrt(
        ((base.size - 1) * var_base + (cand.size - 1) * var_cand) / denominator
    )
    if pooled <= 0:
        return None
    return round(float((np.mean(cand) - np.mean(base)) / pooled), 6)


def welch_p_value(
    baseline: Sequence[float],
    candidate: Sequence[float],
    min_sample_size: int = 2,
) -> Optional[float]:
    """Welch's t-test p-value, or None when there is too little data."""
    base = np.asarray(list(baseline), dtype=float)
    cand = np.asarray(list(candidate), dtype=float)
    if base.size < min_sample_size or cand.size < min_sample_size:
        return None
    # Near-constant samples make the t-statistic numerically meaningless (scipy
    # warns about catastrophic cancellation), so answer directly instead.
    tolerance = 1e-12
    if float(np.var(base)) <= tolerance and float(np.var(cand)) <= tolerance:
        return 0.0 if abs(float(np.mean(base)) - float(np.mean(cand))) > tolerance else 1.0
    try:
        from scipy import stats

        with warnings.catch_warnings():
            # scipy warns "Precision loss ... catastrophic cancellation" when the
            # two samples are nearly identical. In that case the p-value is not
            # trustworthy, so treat the warning as a hard "no answer".
            warnings.simplefilter("error", RuntimeWarning)
            _, p_value = stats.ttest_ind(base, cand, equal_var=False)
        if p_value is None or math.isnan(float(p_value)):
            return None
        return round(float(p_value), 6)
    except Exception:
        return None


def mann_whitney_p_value(
    baseline: Sequence[float],
    candidate: Sequence[float],
    min_sample_size: int = 2,
) -> Optional[float]:
    """Two-sided Mann-Whitney U p-value suited to bounded [0, 1] evaluation scores."""
    base = np.asarray(list(baseline), dtype=float)
    cand = np.asarray(list(candidate), dtype=float)
    if base.size < min_sample_size or cand.size < min_sample_size:
        return None
    if float(np.var(base)) <= 1e-12 and float(np.var(cand)) <= 1e-12:
        return 0.0 if abs(float(np.mean(base)) - float(np.mean(cand))) > 1e-12 else 1.0
    try:
        from scipy import stats

        _, p_value = stats.mannwhitneyu(base, cand, alternative="two-sided")
        if p_value is None or math.isnan(float(p_value)):
            return None
        return round(float(p_value), 6)
    except Exception:
        return None


def compare_runs(
    baseline_scores: Sequence[float],
    candidate_scores: Sequence[float],
    metric_name: str = "composite_score",
    pass_threshold: float = 0.7,
    practical_threshold: float = 0.05,
    alpha: float = 0.05,
    confidence: float = DEFAULT_CONFIDENCE,
) -> ComparisonResult:
    """Full baseline/candidate comparison per SYSTEM_DESIGN.md §12."""
    baseline = summarize_scores(baseline_scores, pass_threshold)
    candidate = summarize_scores(candidate_scores, pass_threshold)

    mean_delta = round(candidate.mean - baseline.mean, 6)
    median_delta = round(candidate.median - baseline.median, 6)
    relative_delta = (
        round(mean_delta / baseline.mean, 6) if baseline.mean not in (0, 0.0) else None
    )

    p_value = welch_p_value(baseline_scores, candidate_scores)
    np_p_value = mann_whitney_p_value(baseline_scores, candidate_scores)
    delta_ci = bootstrap_delta_ci(baseline_scores, candidate_scores, confidence=confidence)
    candidate_ci = bootstrap_mean_ci(candidate_scores, confidence=confidence)

    statistically_significant = bool(
        (p_value is not None and p_value < alpha)
        or (np_p_value is not None and np_p_value < alpha)
    )
    if delta_ci is not None and delta_ci.resamples > 0:
        # An interval strictly below zero is a drop the resampling agrees on.
        statistically_significant = statistically_significant or delta_ci.upper < 0

    return ComparisonResult(
        metric_name=metric_name,
        baseline=baseline,
        candidate=candidate,
        mean_delta=mean_delta,
        median_delta=median_delta,
        relative_delta=relative_delta,
        pass_rate_delta=round(candidate.pass_rate - baseline.pass_rate, 6),
        effect_size=cohens_d(baseline_scores, candidate_scores),
        p_value=p_value,
        nonparametric_p_value=np_p_value,
        mean_delta_ci=delta_ci,
        candidate_mean_ci=candidate_ci,
        is_statistically_significant=statistically_significant,
        is_practically_significant=bool(mean_delta <= -abs(practical_threshold)),
    )


def collect_case_score_map(results: List[dict]) -> dict:
    """Calculates one weighted composite score per dataset case, keyed by case_key or dataset_case_id."""
    totals: dict = {}
    required_failures = set()
    for idx, result in enumerate(results):
        if result.get("status") == "SKIPPED":
            continue
        case_id = str(result.get("case_key") or result.get("dataset_case_id") or result.get("session_id") or idx)
        if result.get("is_required") and result.get("status") in {"FAILED", "ERROR"}:
            required_failures.add(case_id)
        raw = result.get("score")
        if raw is None:
            continue
        try:
            score = float(raw)
            weight = float(result.get("weight", 1.0))
        except (TypeError, ValueError):
            continue
        weighted_score, total_weight = totals.get(case_id, (0.0, 0.0))
        totals[case_id] = weighted_score + score * weight, total_weight + weight
    for case_id in required_failures:
        totals.setdefault(case_id, (0.0, 0.0))
    return {
        case_id: (0.0 if case_id in required_failures else score / weight)
        for case_id, (score, weight) in totals.items()
        if case_id in required_failures or weight > 0
    }


def collect_case_scores(results: List[dict]) -> List[float]:
    """Calculates one weighted composite for each scored dataset case."""
    return list(collect_case_score_map(results).values())


def pool_case_score_maps(score_maps: Sequence[dict]) -> dict:
    """Pools per-case score maps across multiple baseline runs into a mean score per case."""
    acc: dict = {}
    for smap in score_maps:
        for case_id, score in smap.items():
            total, count = acc.get(case_id, (0.0, 0))
            acc[case_id] = (total + float(score), count + 1)
    return {case_id: total / count for case_id, (total, count) in acc.items() if count > 0}


def paired_comparison(
    baseline_by_case: dict,
    candidate_by_case: dict,
    min_effect_size: float = 0.025,
    alpha: float = 0.05,
    resamples: int = DEFAULT_BOOTSTRAP_RESAMPLES,
) -> dict:
    """Paired per-case comparison against a pinned baseline (Wilcoxon signed-rank + paired bootstrap CI)."""
    common = sorted(set(baseline_by_case.keys()) & set(candidate_by_case.keys()))
    if not common:
        return {
            "matched_cases": 0,
            "mean_delta": 0.0,
            "p_value": None,
            "ci_lower": None,
            "ci_upper": None,
            "is_statistically_significant": False,
            "is_practically_significant": False,
        }

    diffs = np.asarray([float(candidate_by_case[k]) - float(baseline_by_case[k]) for k in common], dtype=float)
    mean_delta = round(float(np.mean(diffs)), 6)
    non_zero = diffs[np.abs(diffs) > 1e-12]

    p_value: Optional[float] = None
    if non_zero.size == 0:
        p_value = 1.0
    elif diffs.size >= 2:
        try:
            from scipy import stats

            if non_zero.size >= 6:
                _, p_raw = stats.wilcoxon(non_zero, alternative="less")
            else:
                _, p_raw = stats.ttest_1samp(diffs, 0.0, alternative="less")
            if p_raw is not None and not math.isnan(float(p_raw)):
                p_value = round(float(p_raw), 6)
        except Exception:
            p_value = None

    ci_lower: Optional[float] = None
    ci_upper: Optional[float] = None
    if diffs.size >= 2:
        rng = np.random.default_rng(_RNG_SEED)
        draws = rng.choice(diffs, size=(resamples, diffs.size), replace=True).mean(axis=1)
        ci_lower = round(float(np.percentile(draws, 2.5)), 6)
        ci_upper = round(float(np.percentile(draws, 97.5)), 6)

    stat_sig = bool((p_value is not None and p_value < alpha) or (ci_upper is not None and ci_upper < 0.0))
    prac_sig = bool(mean_delta <= -abs(min_effect_size))
    return {
        "matched_cases": len(common),
        "mean_delta": mean_delta,
        "p_value": p_value,
        "ci_lower": ci_lower,
        "ci_upper": ci_upper,
        "is_statistically_significant": stat_sig,
        "is_practically_significant": prac_sig,
    }

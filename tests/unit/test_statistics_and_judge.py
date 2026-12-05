"""Tests for the Phase 10 additions: bootstrap statistics and judge honesty."""
import pytest
from traject_evaluator_sdk.evaluators.llm_judge import (
    GRADER_ANTHROPIC,
    GRADER_HEURISTIC,
    GRADER_OPENAI,
    LLMJudgeEvaluator,
)
from traject_regression.statistics import (
    bootstrap_delta_ci,
    bootstrap_mean_ci,
    cohens_d,
    collect_case_scores,
    compare_runs,
    summarize_scores,
    welch_p_value,
)

from tests.unit.test_bugfix_regressions import _trajectory  # noqa: F401  (shared helper)

# ── SYSTEM_DESIGN §12 / PRD FR-09: distributions and confidence intervals ───

def test_summarize_scores_reports_the_distribution_and_pass_rate():
    dist = summarize_scores([1.0, 0.9, 0.8, 0.2, 0.1], pass_threshold=0.7)
    assert dist.count == 5
    assert dist.mean == pytest.approx(0.6)
    assert dist.median == pytest.approx(0.8)
    assert dist.minimum == pytest.approx(0.1)
    assert dist.maximum == pytest.approx(1.0)
    assert dist.pass_rate == pytest.approx(0.6)  # three of five at or above 0.7


def test_summarize_scores_handles_an_empty_run():
    dist = summarize_scores([])
    assert dist.count == 0
    assert dist.pass_rate == 0.0


def test_bootstrap_mean_ci_brackets_the_mean_and_is_reproducible():
    scores = [0.9, 0.85, 0.95, 0.8, 0.92, 0.88]
    first = bootstrap_mean_ci(scores)
    second = bootstrap_mean_ci(scores)
    assert first is not None
    assert first.lower <= first.statistic <= first.upper
    assert first.resamples == 2000
    # A fixed seed keeps a reported interval auditable (FR-14).
    assert (first.lower, first.upper) == (second.lower, second.upper)


def test_bootstrap_mean_ci_does_not_invent_an_interval_for_one_observation():
    ci = bootstrap_mean_ci([0.5])
    assert ci is not None
    assert ci.method == "single_observation"
    assert ci.lower == ci.upper == 0.5
    assert ci.resamples == 0


def test_bootstrap_delta_ci_excludes_zero_for_a_real_drop():
    ci = bootstrap_delta_ci(
        baseline=[0.95, 0.92, 0.97, 0.94, 0.96],
        candidate=[0.41, 0.38, 0.45, 0.40, 0.42],
    )
    assert ci is not None
    assert ci.upper < 0, "a genuine drop should give an interval strictly below zero"
    assert ci.lower <= ci.statistic <= ci.upper


def test_bootstrap_delta_ci_includes_zero_when_nothing_changed():
    ci = bootstrap_delta_ci(
        baseline=[0.80, 0.85, 0.78, 0.83, 0.81],
        candidate=[0.82, 0.79, 0.84, 0.80, 0.83],
    )
    assert ci is not None
    assert ci.lower <= 0 <= ci.upper


def test_cohens_d_is_none_rather_than_zero_when_undefined():
    """Zero pooled spread with different means is infinite, not 'no effect'."""
    assert cohens_d([1.0, 1.0, 1.0], [0.0, 0.0, 0.0]) is None
    assert cohens_d([], [0.1]) is None
    d = cohens_d([0.9, 0.85, 0.95], [0.4, 0.35, 0.45])
    assert d is not None and d < -1


def test_welch_p_value_needs_enough_data_and_stays_finite():
    assert welch_p_value([0.9], [0.4]) is None
    p = welch_p_value([0.9, 0.85, 0.95, 0.92], [0.4, 0.35, 0.45, 0.42])
    assert p is not None and 0.0 <= p <= 1.0
    # Identical constant samples: unambiguous, and no scipy warning.
    assert welch_p_value([1.0, 1.0, 1.0], [1.0, 1.0, 1.0]) == 1.0


def test_compare_runs_reports_statistical_and_practical_significance():
    result = compare_runs(
        baseline_scores=[0.95, 0.92, 0.97, 0.94, 0.96],
        candidate_scores=[0.41, 0.38, 0.45, 0.40, 0.42],
    )
    assert result.mean_delta < -0.5
    assert result.pass_rate_delta == pytest.approx(-1.0)
    assert result.is_statistically_significant is True
    assert result.is_practically_significant is True
    assert result.mean_delta_ci is not None and result.mean_delta_ci.upper < 0
    assert result.method == "bootstrap+welch_t"


def test_compare_runs_does_not_cry_regression_over_noise():
    result = compare_runs(
        baseline_scores=[0.80, 0.85, 0.78, 0.83, 0.81],
        candidate_scores=[0.82, 0.79, 0.84, 0.80, 0.83],
    )
    assert result.is_practically_significant is False
    assert result.mean_delta_ci is not None
    assert result.mean_delta_ci.lower <= 0 <= result.mean_delta_ci.upper


def test_collect_case_scores_skips_null_and_unparseable_scores():
    rows = [{"score": "0.5"}, {"score": None}, {"score": 1.0}, {"score": "n/a"}, {}]
    assert collect_case_scores(rows) == [0.5, 1.0]


# ── FR-07: the judge must not claim a model graded when none did ────────────

def test_judge_reports_the_heuristic_backend_when_no_api_key_is_configured(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    judge = LLMJudgeEvaluator(config={"model_provider": "openai", "model_name": "gpt-4o"})
    assert judge.grader == GRADER_HEURISTIC


def test_judge_selects_the_provider_when_a_key_is_present(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    judge = LLMJudgeEvaluator(config={"model_provider": "anthropic"})
    assert judge.grader == GRADER_ANTHROPIC

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    judge = LLMJudgeEvaluator(config={"model_provider": "openai"})
    assert judge.grader == GRADER_OPENAI


def test_judge_config_api_key_takes_precedence_over_the_environment(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    judge = LLMJudgeEvaluator(config={"model_provider": "anthropic", "api_key": "inline"})
    assert judge.grader == GRADER_ANTHROPIC


@pytest.mark.asyncio
async def test_judge_metadata_names_the_heuristic_rather_than_a_model(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    judge = LLMJudgeEvaluator(config={"model_provider": "openai", "model_name": "gpt-4o"})

    result = await judge.evaluate(
        _trajectory(["web_search"]),
        reference={"input": "find a flight", "expected_output": "flight found"},
    )
    assert result.metadata["grader"] == GRADER_HEURISTIC
    assert result.metadata["is_model_graded"] is False
    assert result.metadata["judge_model"] == "heuristic/deterministic-rubric"
    assert "gpt-4o" not in result.metadata["judge_model"]


def test_judge_parses_a_structured_grade_from_a_model_response():
    judge = LLMJudgeEvaluator(config={})
    grade = judge._parse_grade(
        'Here is my grade:\n{"score": 0.42, "confidence": 0.9, '
        '"rationale": "Missed the booking step.", '
        '"criterion_scores": {"relevance": 0.3, "faithfulness": 0.6}}'
    )
    assert grade is not None
    assert grade.score == pytest.approx(0.42)
    assert grade.confidence == pytest.approx(0.9)
    assert grade.criterion_scores["relevance"] == pytest.approx(0.3)


def test_judge_grade_parser_rejects_unusable_responses():
    judge = LLMJudgeEvaluator(config={})
    assert judge._parse_grade("") is None
    assert judge._parse_grade("I am unable to grade this.") is None


def test_judge_prompt_asks_for_the_json_contract():
    judge = LLMJudgeEvaluator(config={})
    prompt = judge._build_prompt("input", ["- Tool: web_search({})"], "output", "expected")
    assert "Respond with JSON only" in prompt
    assert '"criterion_scores"' in prompt
    assert "relevance" in prompt


@pytest.mark.asyncio
async def test_judge_calls_mocked_openai_provider_and_records_model_grade(monkeypatch):
    from datetime import datetime, timezone
    from unittest.mock import AsyncMock, MagicMock

    import httpx
    from traject_schemas.evaluators import ResultStatus
    from traject_schemas.events import CanonicalEvent, EventType
    from traject_trajectory.reconstruction import SessionTrajectory

    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()
    mock_response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": (
                        '{"score": 0.88, "confidence": 0.94, '
                        '"rationale": "Accurate tool usage.", '
                        '"criterion_scores": {"relevance": 0.9, "faithfulness": 0.86}}'
                    )
                }
            }
        ]
    }
    post_spy = AsyncMock(return_value=mock_response)
    monkeypatch.setattr(httpx.AsyncClient, "post", post_spy)

    judge = LLMJudgeEvaluator(config={
        "model_provider": "openai",
        "model_name": "gpt-4o-mini",
        "api_key": "sk-test-mocked",
    })
    traj = SessionTrajectory(
        trace_id="t-mock-judge",
        is_complete=True,
        events=[
            CanonicalEvent(
                event_id="e1",
                trace_id="t-mock-judge",
                span_id="s1",
                timestamp=datetime.now(timezone.utc),
                event_type=EventType.LLM_CALL,
                name="llm.answer",
                result="42",
            )
        ],
        trajectory_hash="h1",
        total_spans=1,
    )
    res = await judge.evaluate(traj, reference={"input": "Meaning?", "expected_output": "42"})
    post_spy.assert_awaited_once()
    assert res.status == ResultStatus.PASSED
    assert res.score == 0.88
    assert res.metadata["grader"] == "openai"
    assert res.metadata["is_model_graded"] is True
    assert res.metadata["judge_model"] == "openai/gpt-4o-mini"
    assert res.metadata["confidence"] == 0.94

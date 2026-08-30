"""Traject Built-in Evaluators."""
from .exact_match_evaluator import ExactMatchEvaluator
from .llm_judge import LLMJudgeEvaluator
from .safety_policy_evaluator import SafetyPolicyEvaluator
from .tool_correctness_evaluator import ToolCorrectnessEvaluator
from .trajectory_evaluator import TrajectoryEvaluator

BUILTIN_EVALUATORS = {
    "trajectory_match": TrajectoryEvaluator,
    "exact_match": ExactMatchEvaluator,
    "safety_policy": SafetyPolicyEvaluator,
    "tool_correctness": ToolCorrectnessEvaluator,
    "llm_judge": LLMJudgeEvaluator,
}

__all__ = [
    "ExactMatchEvaluator",
    "LLMJudgeEvaluator",
    "SafetyPolicyEvaluator",
    "ToolCorrectnessEvaluator",
    "TrajectoryEvaluator",
    "BUILTIN_EVALUATORS",
]

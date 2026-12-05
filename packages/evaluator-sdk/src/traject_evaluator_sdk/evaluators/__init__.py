"""Traject Built-in Evaluators."""
from .custom_rule_evaluator import CustomRuleEvaluator
from .exact_match_evaluator import ExactMatchEvaluator
from .json_schema_evaluator import JsonSchemaEvaluator
from .latency_evaluator import LatencyEvaluator
from .llm_judge import LLMJudgeEvaluator
from .safety_policy_evaluator import SafetyPolicyEvaluator
from .token_cost_evaluator import TokenCostEvaluator
from .tool_correctness_evaluator import ToolCorrectnessEvaluator
from .trajectory_evaluator import TrajectoryEvaluator

BUILTIN_EVALUATORS = {
    "trajectory_match": TrajectoryEvaluator,
    "exact_match": ExactMatchEvaluator,
    "safety_policy": SafetyPolicyEvaluator,
    "tool_correctness": ToolCorrectnessEvaluator,
    "llm_judge": LLMJudgeEvaluator,
    "json_schema": JsonSchemaEvaluator,
    "latency": LatencyEvaluator,
    "token_cost": TokenCostEvaluator,
    "custom_rule": CustomRuleEvaluator,
}

__all__ = [
    "CustomRuleEvaluator",
    "ExactMatchEvaluator",
    "JsonSchemaEvaluator",
    "LatencyEvaluator",
    "LLMJudgeEvaluator",
    "SafetyPolicyEvaluator",
    "TokenCostEvaluator",
    "ToolCorrectnessEvaluator",
    "TrajectoryEvaluator",
    "BUILTIN_EVALUATORS",
]

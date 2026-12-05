import re
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ValidationError
from traject_schemas.evaluators import EvaluationResultSchema, ResultStatus
from traject_schemas.evidence import EvidenceType, StructuredEvidence
from traject_trajectory.reconstruction import SessionTrajectory

from ..base import BaseEvaluator

AllowedField = Literal[
    "tool_names",
    "event_count",
    "error_count",
    "total_latency_ms",
    "total_tokens",
    "final_output",
]
AllowedOp = Literal["contains", "not_contains", "eq", "neq", "lte", "gte", "matches"]


class CustomRuleCondition(BaseModel):
    field: AllowedField
    op: AllowedOp
    value: Union[str, int, float, bool]
    description: Optional[str] = None


class CustomRuleConfig(BaseModel):
    rules: List[CustomRuleCondition]


class CustomRuleEvaluator(BaseEvaluator):
    """Evaluates trajectories against validated, non-executable declarative JSON rules."""

    name = "custom_rule"

    def _extract_field(self, trajectory: SessionTrajectory, field: AllowedField) -> Any:
        events = trajectory.events or []
        if field == "tool_names":
            return [e.tool_name for e in events if e.tool_name]
        if field == "event_count":
            return len(events)
        if field == "error_count":
            return sum(1 for e in events if e.error)
        if field == "total_latency_ms":
            return sum(int(e.latency_ms or 0) for e in events)
        if field == "total_tokens":
            return sum(int(e.tokens_in or 0) + int(e.tokens_out or 0) for e in events)
        if field == "final_output":
            for e in reversed(events):
                if e.result is not None:
                    return str(e.result)
            return ""
        return None

    def _check_condition(self, actual: Any, cond: CustomRuleCondition) -> bool:
        op = cond.op
        expected = cond.value
        if op == "contains":
            return str(expected) in actual if isinstance(actual, (list, str)) else False
        if op == "not_contains":
            return str(expected) not in actual if isinstance(actual, (list, str)) else True
        if op == "eq":
            return actual == expected
        if op == "neq":
            return actual != expected
        if op == "lte":
            return isinstance(actual, (int, float)) and isinstance(expected, (int, float)) and actual <= expected
        if op == "gte":
            return isinstance(actual, (int, float)) and isinstance(expected, (int, float)) and actual >= expected
        if op == "matches":
            return bool(re.search(str(expected), str(actual or "")))
        return False

    async def evaluate(
        self,
        trajectory: SessionTrajectory,
        reference: Optional[Dict[str, Any]] = None,
    ) -> EvaluationResultSchema:
        raw_rules = self.config.get("rules")
        if not isinstance(raw_rules, list) or len(raw_rules) == 0:
            return EvaluationResultSchema(
                score=None,
                status=ResultStatus.ERROR,
                evidence=[
                    StructuredEvidence(
                        evidence_type=EvidenceType.CONSTRAINT_VIOLATION,
                        message="Custom rule evaluator requires a non-empty 'rules' list",
                    )
                ],
                metadata={"error": "invalid_rules_config"},
            )

        try:
            parsed = CustomRuleConfig(rules=raw_rules)
        except ValidationError as exc:
            return EvaluationResultSchema(
                score=None,
                status=ResultStatus.ERROR,
                evidence=[
                    StructuredEvidence(
                        evidence_type=EvidenceType.CONSTRAINT_VIOLATION,
                        message=f"Invalid declarative rule definition: {exc.errors()[0].get('msg', 'validation error')}",
                    )
                ],
                metadata={"error": "invalid_rule_schema"},
            )

        passed_count = 0
        evidence: List[StructuredEvidence] = []
        for cond in parsed.rules:
            actual = self._extract_field(trajectory, cond.field)
            ok = self._check_condition(actual, cond)
            if ok:
                passed_count += 1
            else:
                evidence.append(
                    StructuredEvidence(
                        evidence_type=EvidenceType.CONSTRAINT_VIOLATION,
                        field_path=cond.field,
                        expected_value=f"{cond.op} {cond.value}",
                        actual_value=str(actual),
                        message=cond.description or f"Rule failed: {cond.field} {cond.op} {cond.value}",
                    )
                )

        score = round(passed_count / len(parsed.rules), 4)
        status = ResultStatus.PASSED if passed_count == len(parsed.rules) else ResultStatus.FAILED
        return EvaluationResultSchema(
            score=score,
            status=status,
            evidence=evidence,
            metadata={"rules_evaluated": len(parsed.rules), "rules_passed": passed_count},
        )

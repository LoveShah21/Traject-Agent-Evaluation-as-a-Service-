import time
from typing import Any, Dict, List, Optional

from traject_schemas.evaluators import EvaluationResultSchema, ResultStatus
from traject_schemas.evidence import EvidenceType, StructuredEvidence
from traject_trajectory.reconstruction import SessionTrajectory

from traject_evaluator_sdk.base import BaseEvaluator


class TokenCostEvaluator(BaseEvaluator):
    """Checks total tokens and estimated LLM cost against configured budgets."""

    async def evaluate(
        self,
        session: SessionTrajectory,
        reference: Optional[Dict[str, Any]] = None,
    ) -> EvaluationResultSchema:
        start = time.time()
        ref = reference or {}
        constraints = ref.get("constraints") or {}
        max_tokens = self.config.get("max_tokens") or constraints.get("max_tokens") or 10000
        max_cost = self.config.get("max_cost") or constraints.get("max_cost")

        total_tokens = sum((e.tokens_in or 0) + (e.tokens_out or 0) for e in session.events)
        total_cost = sum(float(e.cost or 0.0) for e in session.events)

        evidence: List[StructuredEvidence] = []
        if max_tokens is not None and total_tokens > int(max_tokens):
            evidence.append(StructuredEvidence(
                evidence_type=EvidenceType.CONSTRAINT_VIOLATION,
                field_path="session.total_tokens",
                expected_value={"max_tokens": int(max_tokens)},
                actual_value={"total_tokens": total_tokens},
                message=f"Total tokens {total_tokens} exceeded budget {int(max_tokens)}",
            ))
        if max_cost is not None and total_cost > float(max_cost):
            evidence.append(StructuredEvidence(
                evidence_type=EvidenceType.CONSTRAINT_VIOLATION,
                field_path="session.total_cost",
                expected_value={"max_cost": float(max_cost)},
                actual_value={"total_cost": round(total_cost, 6)},
                message=f"Total cost ${total_cost:.4f} exceeded budget ${float(max_cost):.4f}",
            ))

        if not evidence:
            score = 1.0
            status = ResultStatus.PASSED
        else:
            score = round(min(1.0, int(max_tokens) / max(total_tokens, 1)) if max_tokens else 0.0, 4)
            status = ResultStatus.FAILED

        return EvaluationResultSchema(
            score=score,
            status=status,
            duration_ms=max(0, int((time.time() - start) * 1000)),
            evidence=evidence,
            metadata={"total_tokens": total_tokens, "total_cost": round(total_cost, 6)},
        )

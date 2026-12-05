import time
from typing import Any, Dict, List, Optional

from traject_schemas.evaluators import EvaluationResultSchema, ResultStatus
from traject_schemas.evidence import EvidenceType, StructuredEvidence
from traject_trajectory.reconstruction import SessionTrajectory

from traject_evaluator_sdk.base import BaseEvaluator


class LatencyEvaluator(BaseEvaluator):
    """Checks total session latency against a configured or case-level budget (ms)."""

    async def evaluate(
        self,
        session: SessionTrajectory,
        reference: Optional[Dict[str, Any]] = None,
    ) -> EvaluationResultSchema:
        start = time.time()
        ref = reference or {}
        constraints = ref.get("constraints") or {}
        max_latency_ms = float(self.config.get("max_latency_ms") or constraints.get("max_latency_ms") or 5000.0)

        observed_ms = 0.0
        if session.start_time and session.end_time:
            observed_ms = max(0.0, (session.end_time - session.start_time).total_seconds() * 1000.0)
        else:
            observed_ms = float(sum(e.latency_ms or 0 for e in session.events))

        evidence: List[StructuredEvidence] = []
        if observed_ms <= max_latency_ms:
            score = 1.0
            status = ResultStatus.PASSED
        else:
            ratio = max_latency_ms / max(observed_ms, 1.0)
            score = round(max(0.0, min(1.0, ratio)), 4)
            status = ResultStatus.FAILED
            evidence.append(StructuredEvidence(
                evidence_type=EvidenceType.CONSTRAINT_VIOLATION,
                field_path="session.latency_ms",
                expected_value={"max_latency_ms": max_latency_ms},
                actual_value={"observed_ms": round(observed_ms, 2)},
                message=f"Session latency {observed_ms:.1f}ms exceeded budget {max_latency_ms:.1f}ms",
            ))

        return EvaluationResultSchema(
            score=score,
            status=status,
            duration_ms=max(0, int((time.time() - start) * 1000)),
            evidence=evidence,
            metadata={"observed_ms": round(observed_ms, 2), "max_latency_ms": max_latency_ms},
        )

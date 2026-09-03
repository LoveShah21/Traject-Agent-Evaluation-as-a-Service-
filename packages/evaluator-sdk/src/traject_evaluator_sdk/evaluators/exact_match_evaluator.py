import re
import time
from typing import Any, Dict, Optional

from traject_schemas.evaluators import EvaluationResultSchema, ResultStatus
from traject_schemas.events import EventType
from traject_schemas.evidence import EvidenceType, StructuredEvidence
from traject_trajectory.reconstruction import SessionTrajectory

from traject_evaluator_sdk.base import BaseEvaluator, EvaluatorContext


class ExactMatchEvaluator(BaseEvaluator):
    """Evaluates whether the final agent output matches expected output criteria (exact, substring, or regex)."""

    async def evaluate(
        self,
        trajectory: SessionTrajectory,
        reference: Optional[Dict[str, Any]] = None,
        context: Optional[EvaluatorContext] = None
    ) -> EvaluationResultSchema:
        start_time = time.time()
        ref = reference or {}
        expected_output = ref.get("expected_output")

        if not expected_output:
            return EvaluationResultSchema(
                score=1.0,
                status=ResultStatus.PASSED,
                duration_ms=0,
                evidence=[],
                metadata={"info": "No expected_output defined"}
            )

        actual_output = None
        evidence = []

        # Find final output from trajectory events
        for event in reversed(trajectory.events):
            if event.event_type == EventType.LLM_CALL and event.result:
                actual_output = str(event.result)
                break
            elif event.event_type == EventType.AGENT_DECISION and event.metadata.get("output.text"):
                actual_output = str(event.metadata["output.text"])
                break

        if actual_output is None and trajectory.events:
            last_event = trajectory.events[-1]
            actual_output = str(last_event.result or last_event.metadata.get("output.text") or "")

        actual_clean = (actual_output or "").strip().lower()
        expected_clean = str(expected_output).strip().lower()

        score = 0.0
        status = ResultStatus.FAILED

        if actual_clean == expected_clean:
            score = 1.0
            status = ResultStatus.PASSED
        elif expected_clean in actual_clean:
            score = 1.0
            status = ResultStatus.PASSED
        else:
            # Check if regex match
            try:
                if re.search(expected_clean, actual_clean):
                    score = 1.0
                    status = ResultStatus.PASSED
            except Exception:
                pass

        if status == ResultStatus.FAILED:
            evidence.append(StructuredEvidence(
                evidence_type=EvidenceType.RUBRIC_MISMATCH,
                expected_value=expected_output,
                actual_value=actual_output,
                message=f"Agent output did not match expected criteria '{expected_output}'"
            ))

        duration_ms = max(0, int((time.time() - start_time) * 1000))

        return EvaluationResultSchema(
            score=round(score, 4),
            status=status,
            duration_ms=duration_ms,
            evidence=evidence,
            metadata={
                "expected": expected_output,
                "actual": actual_output
            }
        )

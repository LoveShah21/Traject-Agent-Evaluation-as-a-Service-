import time
from typing import Any, Dict, List, Optional

from traject_schemas.evaluators import EvaluationResultSchema, ResultStatus
from traject_schemas.events import EventType
from traject_schemas.evidence import EvidenceType, StructuredEvidence
from traject_trajectory.matcher import _are_tools_semantically_equivalent
from traject_trajectory.reconstruction import SessionTrajectory

from traject_evaluator_sdk.base import BaseEvaluator, EvaluatorContext


class ToolCorrectnessEvaluator(BaseEvaluator):
    """Evaluates whether all tool calls executed successfully without runtime exceptions."""

    async def evaluate(
        self,
        trajectory: SessionTrajectory,
        reference: Optional[Dict[str, Any]] = None,
        context: Optional[EvaluatorContext] = None
    ) -> EvaluationResultSchema:
        start_time = time.time()
        tool_events = [e for e in trajectory.events if e.event_type == EventType.TOOL_CALL]
        evidence: List[StructuredEvidence] = []

        failed_tools = 0
        recovered_errors = 0
        for idx, event in enumerate(tool_events):
            if event.error or event.metadata.get("status") == "ERROR":
                was_recovered = any(
                    _are_tools_semantically_equivalent(event.tool_name, later.tool_name)
                    and not (later.error or (later.metadata or {}).get("status") == "ERROR")
                    for later in tool_events[idx + 1:]
                )
                if was_recovered:
                    recovered_errors += 1
                    continue
                failed_tools += 1
                evidence.append(StructuredEvidence(
                    evidence_type=EvidenceType.CONSTRAINT_VIOLATION,
                    span_id=event.span_id,
                    field_path=f"tool.{event.tool_name}.error",
                    expected_value={"status": "OK"},
                    actual_value={"error": event.error},
                    message=f"Tool '{event.tool_name}' failed during execution: {event.error}"
                ))

        total_tools = max(0, len(tool_events) - recovered_errors)
        if total_tools == 0:
            score = 1.0
            status = ResultStatus.PASSED
        else:
            score = max(0.0, (total_tools - failed_tools) / total_tools)
            status = ResultStatus.PASSED if failed_tools == 0 else ResultStatus.FAILED

        duration_ms = max(0, int((time.time() - start_time) * 1000))

        return EvaluationResultSchema(
            score=round(score, 4),
            status=status,
            duration_ms=duration_ms,
            evidence=evidence,
            metadata={
                "total_tools": total_tools,
                "failed_tools": failed_tools
            }
        )

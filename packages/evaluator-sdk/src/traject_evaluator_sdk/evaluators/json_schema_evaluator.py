import json
import time
from typing import Any, Dict, List, Optional

from traject_schemas.evaluators import EvaluationResultSchema, ResultStatus
from traject_schemas.events import EventType
from traject_schemas.evidence import EvidenceType, StructuredEvidence
from traject_trajectory.reconstruction import SessionTrajectory

from traject_evaluator_sdk.base import BaseEvaluator


class JsonSchemaEvaluator(BaseEvaluator):
    """Validates that the agent's final output is valid JSON matching a schema."""

    async def evaluate(
        self,
        session: SessionTrajectory,
        reference: Optional[Dict[str, Any]] = None,
    ) -> EvaluationResultSchema:
        start = time.time()
        ref = reference or {}
        schema = self.config.get("schema") or (ref.get("constraints") or {}).get("output_schema") or {}

        final_output = ""
        for ev in session.events:
            if ev.event_type == EventType.LLM_CALL and ev.result is not None:
                final_output = ev.result if isinstance(ev.result, str) else json.dumps(ev.result)
            elif ev.event_type == EventType.AGENT_DECISION and ev.metadata.get("output.text"):
                final_output = str(ev.metadata["output.text"])

        evidence: List[StructuredEvidence] = []
        parsed: Any = None
        try:
            parsed = json.loads(final_output) if final_output else None
            if parsed is None:
                raise ValueError("Empty final output")
        except Exception as exc:
            evidence.append(StructuredEvidence(
                evidence_type=EvidenceType.SCHEMA_VIOLATION,
                field_path="output",
                expected_value="valid JSON",
                actual_value=final_output[:200],
                message=f"Final output is not valid JSON: {exc}",
            ))

        if parsed is not None and isinstance(schema, dict):
            expected_type = schema.get("type")
            if expected_type == "object" and not isinstance(parsed, dict):
                evidence.append(StructuredEvidence(
                    evidence_type=EvidenceType.SCHEMA_VIOLATION,
                    field_path="output",
                    expected_value="object",
                    actual_value=type(parsed).__name__,
                    message="Expected JSON object output",
                ))
            elif isinstance(parsed, dict):
                for req_key in schema.get("required", []):
                    if req_key not in parsed:
                        evidence.append(StructuredEvidence(
                            evidence_type=EvidenceType.SCHEMA_VIOLATION,
                            field_path=f"output.{req_key}",
                            expected_value="present",
                            actual_value="missing",
                            message=f"Missing required JSON field '{req_key}'",
                        ))

        score = 1.0 if not evidence else 0.0
        status = ResultStatus.PASSED if not evidence else ResultStatus.FAILED
        return EvaluationResultSchema(
            score=score,
            status=status,
            duration_ms=max(0, int((time.time() - start) * 1000)),
            evidence=evidence,
            metadata={"validator": "json_schema"},
        )

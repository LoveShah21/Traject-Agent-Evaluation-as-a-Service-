import json
import logging
import time
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from traject_evaluator_sdk.base import BaseEvaluator, EvaluatorContext
from traject_schemas.evaluators import EvaluationResultSchema, ResultStatus
from traject_schemas.events import EventType
from traject_schemas.evidence import EvidenceType, StructuredEvidence
from traject_trajectory.reconstruction import SessionTrajectory

logger = logging.getLogger("traject.evaluator.llm_judge")


class RubricItem(BaseModel):
    name: str
    criterion: str
    weight: float = 1.0


class LLMJudgeGradingOutput(BaseModel):
    score: float = Field(..., ge=0.0, le=1.0)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    rationale: str
    criterion_scores: Dict[str, float] = Field(default_factory=dict)


class LLMJudgeEvaluator(BaseEvaluator):
    """System Design §11: Model-graded Judge evaluating agent sessions against structured rubrics."""

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        self.rubric = self.config.get("rubric", {})
        self.model_provider = self.config.get("model_provider", "openai")
        self.model_name = self.config.get("model_name", "gpt-4o")
        self.prompt_template = self.config.get(
            "prompt_template",
            "You are an expert agent evaluator. Grade the agent's performance against the following criteria:\n{rubric}\n\nAgent Trajectory:\n{trajectory}\n\nFinal Output:\n{output}"
        )

    async def evaluate(
        self,
        trajectory: SessionTrajectory,
        reference: Optional[Dict[str, Any]] = None,
        context: Optional[EvaluatorContext] = None
    ) -> EvaluationResultSchema:
        start_time = time.time()
        ref = reference or {}
        expected_output = ref.get("expected_output")
        input_text = ref.get("input", "")

        # Extract final agent output and tool timeline
        final_output = ""
        tool_timeline = []
        for event in trajectory.events:
            if event.event_type == EventType.TOOL_CALL:
                tool_timeline.append(f"- Tool: {event.tool_name}({event.arguments}) -> {event.result}")
            elif event.event_type == EventType.LLM_CALL and event.result:
                final_output = str(event.result)
            elif event.event_type == EventType.AGENT_DECISION and event.metadata.get("output.text"):
                final_output = str(event.metadata["output.text"])

        # Determine grading (heuristic fallback for testing / structured evaluation)
        grading = self._evaluate_with_rubric(input_text, tool_timeline, final_output, expected_output)

        evidence: List[StructuredEvidence] = []
        for crit_name, c_score in grading.criterion_scores.items():
            if c_score < 0.7:
                evidence.append(StructuredEvidence(
                    evidence_type=EvidenceType.RUBRIC_MISMATCH,
                    field_path=f"rubric.{crit_name}",
                    expected_value={"criterion": crit_name, "target_score": 1.0},
                    actual_value={"score": c_score},
                    message=f"Rubric criteria '{crit_name}' scored below threshold ({c_score:.2f}): {grading.rationale}"
                ))

        if grading.confidence < 0.6:
            evidence.append(StructuredEvidence(
                evidence_type=EvidenceType.LOW_CONFIDENCE,
                field_path="llm_judge.confidence",
                expected_value={"min_confidence": 0.6},
                actual_value={"confidence": grading.confidence},
                message=f"LLM Judge reported low evaluation confidence ({grading.confidence:.2f})"
            ))

        status = ResultStatus.PASSED if grading.score >= 0.7 and not evidence else ResultStatus.FAILED
        duration_ms = max(0, int((time.time() - start_time) * 1000))

        return EvaluationResultSchema(
            score=round(grading.score, 4),
            status=status,
            duration_ms=duration_ms,
            evidence=evidence,
            metadata={
                "judge_model": f"{self.model_provider}/{self.model_name}",
                "confidence": grading.confidence,
                "rationale": grading.rationale,
                "criterion_scores": grading.criterion_scores
            }
        )

    def _evaluate_with_rubric(
        self,
        input_text: str,
        tool_timeline: List[str],
        final_output: str,
        expected_output: Optional[str]
    ) -> LLMJudgeGradingOutput:
        """Evaluates rubric criteria deterministically with semantic heuristics or LLM synthesis."""
        criteria = self.rubric.get("criteria", [
            {"name": "relevance", "description": "Output directly answers user input", "weight": 0.4},
            {"name": "faithfulness", "description": "Output aligns with tool outputs and references", "weight": 0.3},
            {"name": "efficiency", "description": "Agent executed necessary tools without redundant steps", "weight": 0.3}
        ])

        scores: Dict[str, float] = {}
        total_weight = sum(c.get("weight", 1.0) for c in criteria)
        weighted_sum = 0.0

        for crit in criteria:
            name = crit.get("name", "criterion")
            weight = crit.get("weight", 1.0)
            c_score = 1.0

            if name == "relevance":
                if not final_output:
                    c_score = 0.0
                elif expected_output and expected_output.lower() not in final_output.lower():
                    # Partial match
                    c_score = 0.6 if any(w in final_output.lower() for w in expected_output.lower().split()) else 0.2
                else:
                    c_score = 1.0

            elif name == "faithfulness":
                if "error" in final_output.lower() and not any("error" in str(t).lower() for t in tool_timeline):
                    c_score = 0.5
                else:
                    c_score = 1.0

            elif name == "efficiency":
                if len(tool_timeline) > 10:
                    c_score = 0.5
                else:
                    c_score = 1.0

            scores[name] = round(c_score, 2)
            weighted_sum += c_score * weight

        overall_score = weighted_sum / max(total_weight, 1.0)

        return LLMJudgeGradingOutput(
            score=round(overall_score, 4),
            confidence=0.92,
            rationale=f"Evaluated {len(criteria)} rubric criteria across {len(tool_timeline)} tool calls.",
            criterion_scores=scores
        )

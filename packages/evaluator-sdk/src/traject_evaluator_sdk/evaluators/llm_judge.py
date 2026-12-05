import json
import logging
import os
import time
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field
from traject_schemas.evaluators import EvaluationResultSchema, ResultStatus
from traject_schemas.events import EventType
from traject_schemas.evidence import EvidenceType, StructuredEvidence
from traject_trajectory.reconstruction import SessionTrajectory

from traject_evaluator_sdk.base import BaseEvaluator, EvaluatorContext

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


# Grading backends. HEURISTIC is not model-graded and must never be reported as
# though it were — see docs/DECISIONS.md, Decision 008.
GRADER_HEURISTIC = "heuristic"
GRADER_ANTHROPIC = "anthropic"
GRADER_OPENAI = "openai"

_PROVIDER_ENDPOINTS = {
    GRADER_ANTHROPIC: "https://api.anthropic.com/v1/messages",
    GRADER_OPENAI: "https://api.openai.com/v1/chat/completions",
}


class LLMJudgeEvaluator(BaseEvaluator):
    """System Design §11: Model-graded Judge evaluating agent sessions against structured rubrics.

    When an API key is configured the judge calls the provider and parses a
    structured grade. When no key is configured it falls back to a deterministic
    rubric heuristic — and says so, in `grader` and `judge_model`, rather than
    claiming a model produced the score.
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        self.rubric = self.config.get("rubric", {})
        self.model_provider = self.config.get("model_provider", "openai")
        self.model_name = self.config.get("model_name", "gpt-4o")
        self.api_key = self.config.get("api_key") or self._api_key_from_env(self.model_provider)
        self.temperature = float(self.config.get("temperature", 0.0))
        self.request_timeout = float(self.config.get("timeout_seconds", 30.0))
        self.require_real_judge = bool(self.config.get("require_real_judge", False))
        self.prompt_template = self.config.get(
            "prompt_template",
            "You are an expert agent evaluator. Grade the agent's performance against the following criteria:\n{rubric}\n\nAgent Trajectory:\n{trajectory}\n\nFinal Output:\n{output}"
        )

    @staticmethod
    def _api_key_from_env(provider: str) -> Optional[str]:
        env_name = {
            GRADER_ANTHROPIC: "ANTHROPIC_API_KEY",
            GRADER_OPENAI: "OPENAI_API_KEY",
        }.get(str(provider).lower())
        return os.environ.get(env_name) if env_name else None

    @property
    def grader(self) -> str:
        """Which backend will actually produce the grade."""
        provider = str(self.model_provider).lower()
        if provider in _PROVIDER_ENDPOINTS and self.api_key:
            return provider
        return GRADER_HEURISTIC

    async def _grade_with_provider(
        self,
        prompt: str,
    ) -> Optional[LLMJudgeGradingOutput]:
        """Calls the configured provider and parses a structured grade.

        Returns None if the call or the parse fails, so the caller can fall back
        to the deterministic grader rather than failing the whole run.
        """
        provider = str(self.model_provider).lower()
        endpoint = _PROVIDER_ENDPOINTS.get(provider)
        if not endpoint or not self.api_key:
            return None

        if provider == GRADER_ANTHROPIC:
            headers = {
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            }
            payload = {
                "model": self.model_name,
                "max_tokens": 1024,
                "temperature": self.temperature,
                "messages": [{"role": "user", "content": prompt}],
            }
        else:
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "content-type": "application/json",
            }
            payload = {
                "model": self.model_name,
                "temperature": self.temperature,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": prompt}],
            }

        try:
            import httpx

            async with httpx.AsyncClient(timeout=self.request_timeout) as client:
                res = await client.post(endpoint, headers=headers, json=payload)
                res.raise_for_status()
                body = res.json()

            if provider == GRADER_ANTHROPIC:
                text = "".join(
                    block.get("text", "")
                    for block in body.get("content", [])
                    if block.get("type") == "text"
                )
            else:
                text = body["choices"][0]["message"]["content"]

            return self._parse_grade(text)
        except Exception as e:
            logger.warning(
                f"LLM judge call to {provider}/{self.model_name} failed ({e}); "
                f"falling back to the deterministic rubric grader"
            )
            return None

    @staticmethod
    def _parse_grade(text: str) -> Optional[LLMJudgeGradingOutput]:
        """Extracts the JSON grade object from a model response."""
        if not text:
            return None
        candidate = text.strip()
        if "{" in candidate:
            candidate = candidate[candidate.index("{"): candidate.rindex("}") + 1]
        try:
            data = json.loads(candidate)
        except Exception:
            return None
        try:
            return LLMJudgeGradingOutput(
                score=max(0.0, min(1.0, float(data.get("score", 0.0)))),
                confidence=max(0.0, min(1.0, float(data.get("confidence", 0.8)))),
                rationale=str(data.get("rationale", "")),
                criterion_scores={
                    str(k): max(0.0, min(1.0, float(v)))
                    for k, v in (data.get("criterion_scores") or {}).items()
                },
            )
        except Exception:
            return None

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

        # Grade with the configured provider when one is available; otherwise
        # fall back to the deterministic rubric heuristic. `grader` records
        # which of the two actually produced this score.
        grading = None
        grader = self.grader
        if grader != GRADER_HEURISTIC:
            prompt = self._build_prompt(input_text, tool_timeline, final_output, expected_output)
            grading = await self._grade_with_provider(prompt)
            if grading is None:
                grader = GRADER_HEURISTIC
        if grading is None:
            if self.require_real_judge:
                duration_ms = max(0, int((time.time() - start_time) * 1000))
                return EvaluationResultSchema(
                    score=None,
                    status=ResultStatus.ERROR,
                    duration_ms=duration_ms,
                    evidence=[
                        StructuredEvidence(
                            evidence_type=EvidenceType.LOW_CONFIDENCE,
                            field_path="llm_judge.provider",
                            message="Real LLM judge required (require_real_judge=true) but no provider key or valid response was available.",
                        )
                    ],
                    metadata={
                        "grader": "error",
                        "judge_model": f"{self.model_provider}/{self.model_name}",
                        "is_model_graded": False,
                        "judge_latency_ms": duration_ms,
                    },
                )
            grading = self._evaluate_with_rubric(
                input_text, tool_timeline, final_output, expected_output
            )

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
                # Names what actually graded this result. When no provider key is
                # configured this reads "heuristic/deterministic-rubric" rather
                # than naming a model that was never called.
                "grader": grader,
                "judge_model": (
                    f"{self.model_provider}/{self.model_name}"
                    if grader != GRADER_HEURISTIC
                    else "heuristic/deterministic-rubric"
                ),
                "is_model_graded": grader != GRADER_HEURISTIC,
                "judge_latency_ms": duration_ms,
                "confidence": grading.confidence,
                "rationale": grading.rationale,
                "criterion_scores": grading.criterion_scores
            }
        )

    def _build_prompt(
        self,
        input_text: str,
        tool_timeline: List[str],
        final_output: str,
        expected_output: Optional[str],
    ) -> str:
        """Renders the judging prompt and appends the required output contract."""
        criteria = self.rubric.get("criteria") or [
            {"name": "relevance", "criterion": "Does the output answer the task?", "weight": 1.0},
            {"name": "faithfulness", "criterion": "Is the output supported by the tool results?", "weight": 1.0},
            {"name": "efficiency", "criterion": "Did the agent avoid unnecessary steps?", "weight": 1.0},
        ]
        rubric_text = "\n".join(
            f"- {c.get('name')} (weight {c.get('weight', 1.0)}): {c.get('criterion', '')}"
            for c in criteria
        )
        body = self.prompt_template.format(
            rubric=rubric_text,
            trajectory="\n".join(tool_timeline) or "(no tool calls)",
            output=final_output or "(no output)",
        )
        criterion_fields = ", ".join(f'"{c.get("name")}": <0..1>' for c in criteria)
        contract = (
            f"\n\nTask input:\n{input_text or '(none)'}"
            f"\n\nReference/expected output:\n{expected_output or '(none provided)'}"
            "\n\nRespond with JSON only, no prose, in exactly this shape:\n"
            '{"score": <0..1>, "confidence": <0..1>, '
            '"rationale": "<one or two sentences>", '
            f'"criterion_scores": {{{criterion_fields}}}}}'
        )
        return body + contract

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

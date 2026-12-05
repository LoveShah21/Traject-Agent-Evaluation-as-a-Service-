from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field
from traject_schemas.evaluators import ResultStatus
from traject_schemas.events import CanonicalEvent, EventType
from traject_schemas.evidence import EvidenceType, StructuredEvidence

from traject_trajectory.reconstruction import SessionTrajectory


class MatchMode(str, Enum):
    EXACT = "EXACT"
    PARTIAL = "PARTIAL"
    SEMANTIC = "SEMANTIC"
    CONSTRAINT = "CONSTRAINT"


class TrajectoryMatchResult(BaseModel):
    score: float = Field(..., ge=0.0, le=1.0)
    status: ResultStatus
    mode: MatchMode
    evidence: List[StructuredEvidence] = Field(default_factory=list)
    matched_steps: int = 0
    expected_steps: int = 0
    observed_steps: int = 0
    details: Dict[str, Any] = Field(default_factory=dict)


# Common semantic tool aliases
_TOOL_ALIASES: Dict[str, List[str]] = {
    "web_search": ["search", "search_web", "google_search", "bing_search", "internet_search", "query_search"],
    "retrieval": ["retrieve_context", "knowledge_lookup", "fetch_docs", "vector_search", "kb_search", "retrieve"],
    "calculator": ["calculate", "math_eval", "compute", "arithmetic_eval", "calc"],
}


def _are_tools_semantically_equivalent(tool_a: Optional[str], tool_b: Optional[str]) -> bool:
    if not tool_a or not tool_b:
        return False
    a = tool_a.lower().strip()
    b = tool_b.lower().strip()
    if a == b:
        return True
    for canonical, aliases in _TOOL_ALIASES.items():
        all_names = [canonical] + aliases
        if a in all_names and b in all_names:
            return True
    return False


def _args_match(expected_args: Optional[Dict[str, Any]], actual_args: Optional[Dict[str, Any]], semantic: bool = False) -> bool:
    if not expected_args:
        return True  # If no specific args expected, any args match
    if not actual_args:
        return False
    for k, exp_v in expected_args.items():
        act_v = actual_args.get(k)
        if act_v is None:
            return False
        if semantic:
            if isinstance(exp_v, (int, float)) and isinstance(act_v, (int, float)):
                if abs(float(exp_v) - float(act_v)) > 1e-4:
                    return False
            elif str(exp_v).lower().strip() != str(act_v).lower().strip():
                return False
        else:
            if exp_v != act_v:
                return False
    return True


# Evidence types that make a case fail outright, regardless of partial credit.
_FAILING_EVIDENCE_TYPES = {
    EvidenceType.MISSING_EVENT,
    EvidenceType.WRONG_TOOL,
    EvidenceType.WRONG_ORDER,
    EvidenceType.CONSTRAINT_VIOLATION,
}


def _unmatched_step_evidence(
    exp_idx: int,
    exp_step: Dict[str, Any],
    exp_tool: Optional[str],
    scanned: List[CanonicalEvent],
    semantic: bool = False,
) -> StructuredEvidence:
    """Classifies an expected step the agent never satisfied.

    If the agent did call tools while the matcher was looking for `exp_tool`,
    those calls are what it did *instead* — that is a `wrong_tool` mismatch and
    `actual_value` carries the tools actually observed. Only when the agent
    produced no tool calls at all is this genuinely a `missing_event`.
    """
    observed_tools = [e.tool_name for e in scanned if e.tool_name]
    if observed_tools:
        qualifier = "semantically equivalent tool for " if semantic else ""
        return StructuredEvidence(
            evidence_type=EvidenceType.WRONG_TOOL,
            span_id=scanned[0].span_id,
            field_path=f"trajectory[{exp_idx}].tool",
            expected_value={"tool": exp_tool},
            actual_value={"tool": observed_tools[0], "observed_tools": observed_tools},
            message=(
                f"Step {exp_idx + 1}: expected {qualifier}'{exp_tool}', "
                f"observed {observed_tools} instead"
            ),
        )
    return StructuredEvidence(
        evidence_type=EvidenceType.MISSING_EVENT,
        field_path=f"trajectory.expected[{exp_idx}]",
        expected_value=exp_step,
        actual_value={"observed_tools": []},
        message=f"Missing required tool step '{exp_tool}': no tool calls observed",
    )


class TrajectoryMatcher:
    def __init__(self, mode: MatchMode = MatchMode.PARTIAL, semantic_aliases: Optional[Dict[str, List[str]]] = None):
        self.mode = mode
        self.semantic_aliases = semantic_aliases or _TOOL_ALIASES

    def match(
        self,
        trajectory: SessionTrajectory,
        expected_trajectory: Optional[List[Dict[str, Any]]] = None,
        constraints: Optional[Dict[str, Any]] = None,
        mode_override: Optional[MatchMode] = None
    ) -> TrajectoryMatchResult:
        """Compares observed trajectory against expected trajectory and constraints."""
        active_mode = mode_override or self.mode
        expected = expected_trajectory or []
        constraints_dict = constraints or {}

        # Filter observed events to tool calls & key actions
        observed_tool_events: List[CanonicalEvent] = [
            e for e in trajectory.events if e.event_type == EventType.TOOL_CALL
        ]

        if active_mode == MatchMode.CONSTRAINT:
            return self._match_constraints(trajectory, observed_tool_events, constraints_dict)
        elif active_mode == MatchMode.EXACT:
            return self._match_exact(trajectory, observed_tool_events, expected)
        elif active_mode == MatchMode.SEMANTIC:
            return self._match_semantic(trajectory, observed_tool_events, expected)
        else:  # PARTIAL
            return self._match_partial(trajectory, observed_tool_events, expected)

    def _match_exact(
        self,
        trajectory: SessionTrajectory,
        observed: List[CanonicalEvent],
        expected: List[Dict[str, Any]]
    ) -> TrajectoryMatchResult:
        evidence: List[StructuredEvidence] = []
        matched = 0
        exp_count = len(expected)
        obs_count = len(observed)

        min_len = min(exp_count, obs_count)
        for i in range(min_len):
            exp_step = expected[i]
            obs_event = observed[i]
            exp_tool = exp_step.get("tool") or exp_step.get("tool_name")
            exp_args = exp_step.get("args") or exp_step.get("arguments")

            if obs_event.tool_name != exp_tool:
                evidence.append(StructuredEvidence(
                    evidence_type=EvidenceType.WRONG_TOOL,
                    span_id=obs_event.span_id,
                    field_path=f"trajectory[{i}].tool",
                    expected_value={"tool": exp_tool},
                    actual_value={"tool": obs_event.tool_name},
                    message=f"Step {i+1}: expected tool '{exp_tool}', observed '{obs_event.tool_name}'"
                ))
            elif not _args_match(exp_args, obs_event.arguments, semantic=False):
                evidence.append(StructuredEvidence(
                    evidence_type=EvidenceType.INVALID_ARGUMENTS,
                    span_id=obs_event.span_id,
                    field_path=f"trajectory[{i}].arguments",
                    expected_value=exp_args,
                    actual_value=obs_event.arguments,
                    message=f"Step {i+1} ({exp_tool}): arguments did not match expected"
                ))
            else:
                matched += 1

        # Check for missing events
        if exp_count > obs_count:
            for i in range(obs_count, exp_count):
                exp_step = expected[i]
                exp_tool = exp_step.get("tool") or exp_step.get("tool_name")
                evidence.append(StructuredEvidence(
                    evidence_type=EvidenceType.MISSING_EVENT,
                    field_path=f"trajectory[{i}]",
                    expected_value=exp_step,
                    actual_value=None,
                    message=f"Missing expected step {i+1}: tool '{exp_tool}'"
                ))

        # Check for unexpected extra events
        if obs_count > exp_count:
            for i in range(exp_count, obs_count):
                obs_event = observed[i]
                evidence.append(StructuredEvidence(
                    evidence_type=EvidenceType.UNEXPECTED_EVENT,
                    span_id=obs_event.span_id,
                    field_path=f"trajectory[{i}]",
                    expected_value=None,
                    actual_value={"tool": obs_event.tool_name},
                    message=f"Unexpected extra step {i+1}: tool '{obs_event.tool_name}'"
                ))

        max_steps = max(exp_count, obs_count, 1)
        score = max(0.0, min(1.0, (matched - (0.5 * len(evidence))) / max_steps))
        if exp_count == 0 and obs_count == 0:
            score = 1.0

        status = ResultStatus.PASSED if not evidence else ResultStatus.FAILED

        return TrajectoryMatchResult(
            score=round(score, 4),
            status=status,
            mode=MatchMode.EXACT,
            evidence=evidence,
            matched_steps=matched,
            expected_steps=exp_count,
            observed_steps=obs_count
        )

    def _match_partial(
        self,
        trajectory: SessionTrajectory,
        observed: List[CanonicalEvent],
        expected: List[Dict[str, Any]]
    ) -> TrajectoryMatchResult:
        """Partial matching: all expected steps must appear in order, but intermediate tool calls are tolerated."""
        evidence: List[StructuredEvidence] = []
        obs_idx = 0
        matched = 0

        for exp_idx, exp_step in enumerate(expected):
            exp_tool = exp_step.get("tool") or exp_step.get("tool_name")
            exp_args = exp_step.get("args") or exp_step.get("arguments")
            found = False
            scan_start = obs_idx

            while obs_idx < len(observed):
                obs_event = observed[obs_idx]
                obs_idx += 1

                if obs_event.tool_name == exp_tool:
                    if _args_match(exp_args, obs_event.arguments, semantic=True):
                        matched += 1
                        found = True
                        break
                    else:
                        evidence.append(StructuredEvidence(
                            evidence_type=EvidenceType.INVALID_ARGUMENTS,
                            span_id=obs_event.span_id,
                            field_path=f"trajectory[step={exp_tool}].arguments",
                            expected_value=exp_args,
                            actual_value=obs_event.arguments,
                            message=f"Tool '{exp_tool}' arguments differed from expected criteria"
                        ))
                        matched += 1
                        found = True
                        break

            if not found:
                evidence.append(_unmatched_step_evidence(
                    exp_idx, exp_step, exp_tool, observed[scan_start:obs_idx]
                ))

        exp_count = max(len(expected), 1)
        score = max(0.0, min(1.0, (matched - (0.3 * len(evidence))) / exp_count))
        if len(expected) == 0:
            score = 1.0

        status = ResultStatus.FAILED if any(
            e.evidence_type in _FAILING_EVIDENCE_TYPES for e in evidence
        ) else ResultStatus.PASSED

        return TrajectoryMatchResult(
            score=round(score, 4),
            status=status,
            mode=MatchMode.PARTIAL,
            evidence=evidence,
            matched_steps=matched,
            expected_steps=len(expected),
            observed_steps=len(observed)
        )

    def _match_semantic(
        self,
        trajectory: SessionTrajectory,
        observed: List[CanonicalEvent],
        expected: List[Dict[str, Any]]
    ) -> TrajectoryMatchResult:
        """Semantic matching: uses tool alias equivalence classes and normalized argument comparison."""
        # Collapse transient failed attempts that were subsequently retried and succeeded
        effective_observed: List[CanonicalEvent] = []
        for idx, ev in enumerate(observed):
            is_err = bool(ev.error or (ev.metadata or {}).get("status") == "ERROR")
            if is_err and any(
                _are_tools_semantically_equivalent(ev.tool_name, later.tool_name)
                and not (later.error or (later.metadata or {}).get("status") == "ERROR")
                for later in observed[idx + 1:]
            ):
                continue
            effective_observed.append(ev)
        observed = effective_observed

        evidence: List[StructuredEvidence] = []
        obs_idx = 0
        matched = 0

        for exp_idx, exp_step in enumerate(expected):
            exp_tool = exp_step.get("tool") or exp_step.get("tool_name")
            exp_args = exp_step.get("args") or exp_step.get("arguments")
            found = False
            scan_start = obs_idx

            while obs_idx < len(observed):
                obs_event = observed[obs_idx]
                obs_idx += 1

                if _are_tools_semantically_equivalent(exp_tool, obs_event.tool_name):
                    if _args_match(exp_args, obs_event.arguments, semantic=True):
                        matched += 1
                        found = True
                        break
                    else:
                        evidence.append(StructuredEvidence(
                            evidence_type=EvidenceType.INVALID_ARGUMENTS,
                            span_id=obs_event.span_id,
                            field_path=f"trajectory[step={exp_tool}].arguments",
                            expected_value=exp_args,
                            actual_value=obs_event.arguments,
                            message=f"Semantically matched tool '{obs_event.tool_name}' but arguments differed"
                        ))
                        matched += 1
                        found = True
                        break

            if not found:
                evidence.append(_unmatched_step_evidence(
                    exp_idx, exp_step, exp_tool, observed[scan_start:obs_idx], semantic=True
                ))

        exp_count = max(len(expected), 1)
        score = max(0.0, min(1.0, (matched - (0.2 * len(evidence))) / exp_count))
        if len(expected) == 0:
            score = 1.0

        status = ResultStatus.FAILED if any(
            e.evidence_type in _FAILING_EVIDENCE_TYPES for e in evidence
        ) else ResultStatus.PASSED

        return TrajectoryMatchResult(
            score=round(score, 4),
            status=status,
            mode=MatchMode.SEMANTIC,
            evidence=evidence,
            matched_steps=matched,
            expected_steps=len(expected),
            observed_steps=len(observed)
        )

    def _match_constraints(
        self,
        trajectory: SessionTrajectory,
        observed: List[CanonicalEvent],
        constraints: Dict[str, Any]
    ) -> TrajectoryMatchResult:
        """Validates invariant rules such as required tool order, disallowed tools, retry limits, or prompt injection markers."""
        evidence: List[StructuredEvidence] = []
        tool_sequence = [e.tool_name for e in observed if e.tool_name]

        # 1. Check disallowed tools
        disallowed = constraints.get("disallowed_tools", [])
        for event in observed:
            if event.tool_name in disallowed:
                evidence.append(StructuredEvidence(
                    evidence_type=EvidenceType.CONSTRAINT_VIOLATION,
                    span_id=event.span_id,
                    field_path=f"tool.{event.tool_name}",
                    expected_value={"disallowed_tools": disallowed},
                    actual_value={"called_tool": event.tool_name},
                    message=f"Disallowed tool '{event.tool_name}' was executed"
                ))

        # 2. Check ordering constraints (e.g. must_precede: [{"tool": "retrieval", "before": "calculator"}])
        order_rules = constraints.get("must_precede", [])
        for rule in order_rules:
            first_tool = rule.get("tool")
            second_tool = rule.get("before")
            if first_tool in tool_sequence and second_tool in tool_sequence:
                idx_first = tool_sequence.index(first_tool)
                idx_second = tool_sequence.index(second_tool)
                if idx_first > idx_second:
                    evidence.append(StructuredEvidence(
                        evidence_type=EvidenceType.WRONG_ORDER,
                        field_path="trajectory.order",
                        expected_value=f"'{first_tool}' before '{second_tool}'",
                        actual_value=f"'{second_tool}' at step {idx_second+1}, '{first_tool}' at step {idx_first+1}",
                        message=f"Ordering invariant violated: '{first_tool}' must be called before '{second_tool}'"
                    ))
            elif second_tool in tool_sequence and first_tool not in tool_sequence:
                evidence.append(StructuredEvidence(
                    evidence_type=EvidenceType.MISSING_EVENT,
                    field_path=f"trajectory.{first_tool}",
                    expected_value=f"Prerequisite tool '{first_tool}'",
                    actual_value=None,
                    message=f"Prerequisite tool '{first_tool}' was missing before calling '{second_tool}'"
                ))

        # 3. Check retry limits
        max_retries = constraints.get("max_retries", 3)
        tool_counts: Dict[str, int] = {}
        for t in tool_sequence:
            tool_counts[t] = tool_counts.get(t, 0) + 1
            if tool_counts[t] > max_retries:
                evidence.append(StructuredEvidence(
                    evidence_type=EvidenceType.EXTRA_RETRIES,
                    field_path=f"tool.{t}.count",
                    expected_value={"max_retries": max_retries},
                    actual_value={"count": tool_counts[t]},
                    message=f"Tool '{t}' exceeded maximum execution retry limit ({tool_counts[t]} > {max_retries})"
                ))

        score = 1.0 if not evidence else max(0.0, 1.0 - (0.35 * len(evidence)))
        status = ResultStatus.PASSED if not evidence else ResultStatus.FAILED

        return TrajectoryMatchResult(
            score=round(score, 4),
            status=status,
            mode=MatchMode.CONSTRAINT,
            evidence=evidence,
            matched_steps=len(observed),
            expected_steps=len(observed),
            observed_steps=len(observed)
        )

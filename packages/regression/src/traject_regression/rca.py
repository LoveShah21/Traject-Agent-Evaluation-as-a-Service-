from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class RootCauseAttribution(BaseModel):
    prompt_drift: float = Field(default=0.0, ge=0.0, le=1.0)
    model_drift: float = Field(default=0.0, ge=0.0, le=1.0)
    tool_shift: float = Field(default=0.0, ge=0.0, le=1.0)
    retrieval_drift: float = Field(default=0.0, ge=0.0, le=1.0)


class RootCauseAnalysisResult(BaseModel):
    primary_cause: str  # 'PROMPT_DRIFT', 'MODEL_DRIFT', 'TOOL_INTERFACE_SHIFT', 'RETRIEVAL_DRIFT', 'CODE_REGRESSION', 'UNKNOWN'
    attribution: RootCauseAttribution
    summary: str
    findings: List[str] = Field(default_factory=list)
    failing_cases: List[Dict[str, Any]] = Field(default_factory=list)
    suggested_actions: List[str] = Field(default_factory=list)


def analyze_root_cause(
    current_run: Dict[str, Any],
    baseline_run: Optional[Dict[str, Any]],
    current_results: List[Dict[str, Any]],
    baseline_results: Optional[List[Dict[str, Any]]] = None,
    agent_version_current: Optional[Dict[str, Any]] = None,
    agent_version_baseline: Optional[Dict[str, Any]] = None
) -> RootCauseAnalysisResult:
    """PRD §11: Diagnoses root cause of regression across prompt, model, tool, and retrieval dimensions."""
    findings = []
    suggested_actions = []
    failing_cases = []

    p_drift = 0.0
    m_drift = 0.0
    t_shift = 0.0
    r_drift = 0.0

    # 1. Inspect Agent Version Metadata (Prompt & Model Drift)
    if agent_version_current and agent_version_baseline:
        # Prompt Hash Check
        p_curr = agent_version_current.get("prompt_hash")
        p_base = agent_version_baseline.get("prompt_hash")
        if p_curr and p_base and p_curr != p_base:
            p_drift += 0.7
            findings.append(f"Prompt hash modified between baseline ({p_base[:8]}) and current ({p_curr[:8]})")
            suggested_actions.append("Review recent system prompt / template changes in agent version")

        # Model Provider / Name Check
        m_curr = f"{agent_version_current.get('model_provider')}/{agent_version_current.get('model_name')}"
        m_base = f"{agent_version_baseline.get('model_provider')}/{agent_version_baseline.get('model_name')}"
        if m_curr != m_base:
            m_drift += 0.8
            findings.append(f"Underlying LLM model changed from '{m_base}' to '{m_curr}'")
            suggested_actions.append(f"Verify if model migration to '{m_curr}' altered reasoning capability or tool calling")

    # 2. Inspect Failing Results and Structured Evidence
    tool_error_count = 0
    missing_tool_count = 0
    wrong_tool_count = 0
    retrieval_mismatch_count = 0
    total_failures = 0

    for res in current_results:
        status = res.get("status")
        if status == "SKIPPED" or res.get("score") is None:
            continue
        score = float(res.get("score", 1.0))
        if status == "FAILED" or score < 0.7:
            total_failures += 1
            failing_cases.append({
                "case_id": res.get("dataset_case_id"),
                "session_id": res.get("session_id"),
                "score": score,
                "status": status,
                "evidence_count": len(res.get("evidence", []) or [])
            })

            evidence_items = res.get("evidence") or []
            for ev in evidence_items:
                if isinstance(ev, dict):
                    etype = ev.get("evidence_type", "")
                    msg = ev.get("message", "")
                else:
                    etype = getattr(ev, "evidence_type", "")
                    msg = getattr(ev, "message", "")

                etype_str = str(etype).upper()
                if "WRONG_TOOL" in etype_str:
                    wrong_tool_count += 1
                    t_shift += 0.4
                elif "MISSING_EVENT" in etype_str:
                    missing_tool_count += 1
                    t_shift += 0.3
                elif "CONSTRAINT_VIOLATION" in etype_str and "retrieval" in str(msg).lower():
                    retrieval_mismatch_count += 1
                    r_drift += 0.5
                elif "CONSTRAINT_VIOLATION" in etype_str:
                    tool_error_count += 1
                    t_shift += 0.3
                elif "INVALID_ARGUMENTS" in etype_str:
                    t_shift += 0.4

    if wrong_tool_count > 0:
        findings.append(f"{wrong_tool_count} cases failed due to WRONG_TOOL mismatch in trajectory")
        suggested_actions.append("Inspect tool routing logic or few-shot examples for selected tools")

    if missing_tool_count > 0:
        findings.append(f"{missing_tool_count} cases omitted required tool invocations")
        suggested_actions.append("Ensure agent trajectory planner enforces mandatory tool requirements")

    if tool_error_count > 0:
        findings.append(f"{tool_error_count} tool execution runtime errors observed")
        suggested_actions.append("Check backend tool service health and argument type compatibility")

    if retrieval_mismatch_count > 0:
        findings.append(f"{retrieval_mismatch_count} cases exhibited retrieval context drift or missing KB documents")
        suggested_actions.append("Audit vector database indexing and retrieval similarity thresholds")

    # Normalize attribution weights
    raw_weights = [p_drift, m_drift, t_shift, r_drift]
    total_w = sum(raw_weights)
    if total_w > 0:
        norm_p = round(p_drift / total_w, 2)
        norm_m = round(m_drift / total_w, 2)
        norm_t = round(t_shift / total_w, 2)
        norm_r = round(r_drift / total_w, 2)
    else:
        norm_p, norm_m, norm_t, norm_r = 0.0, 0.0, 0.0, 0.0

    attribution = RootCauseAttribution(
        prompt_drift=norm_p,
        model_drift=norm_m,
        tool_shift=norm_t,
        retrieval_drift=norm_r
    )

    # Determine primary cause
    if norm_t >= max(norm_p, norm_m, norm_r) and norm_t > 0:
        primary = "TOOL_INTERFACE_SHIFT"
    elif norm_p >= max(norm_m, norm_r) and norm_p > 0:
        primary = "PROMPT_DRIFT"
    elif norm_m >= norm_r and norm_m > 0:
        primary = "MODEL_DRIFT"
    elif norm_r > 0:
        primary = "RETRIEVAL_DRIFT"
    elif total_failures > 0:
        primary = "CODE_REGRESSION"
    else:
        primary = "UNKNOWN"

    summary = f"Root cause diagnostic: {primary}. Identified {total_failures} failing test cases across evaluation run."

    return RootCauseAnalysisResult(
        primary_cause=primary,
        attribution=attribution,
        summary=summary,
        findings=findings,
        failing_cases=failing_cases,
        suggested_actions=suggested_actions
    )

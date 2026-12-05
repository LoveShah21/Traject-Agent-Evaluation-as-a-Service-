import copy
import random
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional


class PerturbationType(str, Enum):
    NONE = "none"
    PROMPT_CHANGE = "prompt_change"
    MODEL_SWAP = "model_swap"
    TOOL_SCHEMA_CHANGE = "tool_schema_change"
    RETRIEVAL_CORPUS_CHANGE = "retrieval_corpus_change"
    NOISE = "noise"


@dataclass
class PerturbationConfig:
    kind: PerturbationType = PerturbationType.NONE
    severity: float = 0.0
    seed: int = 42


# Fixed baseline natural stochastic failure rates (applied identically to baseline, null, and perturbed runs):
# - 2.0% wrong tool: occasional routing/tool-selection hiccup
# - 1.5% missing step: occasional premature termination before final step
# - 1.5% unrecovered error: occasional external API timeout without retry
# Combined ~5% per-case natural failure rate yields realistic non-zero null variance on 20-case runs.
BASELINE_WRONG_TOOL_RATE = 0.02
BASELINE_MISSING_STEP_RATE = 0.015
BASELINE_UNRECOVERED_ERROR_RATE = 0.015


def apply_perturbation(
    plan_steps: List[Dict[str, Any]],
    config: Optional[PerturbationConfig],
    case_index: int = 0,
) -> Dict[str, Any]:
    """Applies baseline stochastic failures/noise and optional regression perturbation.

    Returns a dict with:
      - steps: perturbed tool steps
      - model_name: model identifier to record on LLM spans
      - prompt_hash: prompt hash to record for attribution metadata
      - latency_jitter_ms: extra synthetic latency in ms
    """
    steps = copy.deepcopy(plan_steps)
    if config is None:
        return {
            "steps": steps,
            "model_name": "gpt-4o-mini",
            "prompt_hash": "prompt_v1_baseline",
            "latency_jitter_ms": 0,
            "output_prefix": "",
        }

    # 1. Baseline natural stochastic failures (identical distribution across baseline, null, and perturbed runs)
    base_rng = random.Random(f"{config.seed}:base:{case_index}")
    if steps and base_rng.random() < BASELINE_WRONG_TOOL_RATE:
        steps[-1]["tool"] = "web_search"
        steps[-1]["args"] = {"query": "stochastic fallback"}
    elif len(steps) >= 2 and base_rng.random() < BASELINE_MISSING_STEP_RATE:
        steps.pop()
    elif steps and base_rng.random() < BASELINE_UNRECOVERED_ERROR_RATE:
        steps[0]["simulate_error"] = True
        steps[0]["recoverable"] = False
        steps[0]["error_message"] = "TransientTimeoutError: upstream tool timed out"

    sev = max(0.0, min(1.0, float(config.severity)))
    if config.kind == PerturbationType.NONE and sev <= 0.0:
        sev = 0.30

    rng = random.Random(f"{config.seed}:{config.kind.value}:{case_index}")
    model_name = "gpt-4o-mini"
    prompt_hash = "prompt_v1_baseline"
    latency_jitter_ms = 0
    output_prefix = ""

    if config.kind == PerturbationType.PROMPT_CHANGE and sev > 0.0:
        prompt_hash = f"prompt_v2_perturbed_{int(sev * 100)}"
        if rng.random() < sev and len(steps) >= 2:
            # Drop or swap a required step to simulate instruction drift
            if rng.random() < 0.5:
                steps.pop(0)
            else:
                steps[0], steps[-1] = steps[-1], steps[0]

    elif config.kind == PerturbationType.MODEL_SWAP and sev > 0.0:
        model_name = "gpt-3.5-turbo-instruct"
        if rng.random() < sev and steps:
            # Weaker model calls an unintended tool or drops final calculation
            steps[-1]["tool"] = "web_search"
            steps[-1]["args"] = {"query": "fallback guess"}

    elif config.kind == PerturbationType.TOOL_SCHEMA_CHANGE and sev > 0.0:
        if rng.random() < sev and steps:
            target = steps[min(len(steps) - 1, 1)]
            target["simulate_error"] = True
            target["error_message"] = "SchemaValidationError: unexpected parameter key in tool call"
            target["args"] = {"invalid_param_v2": True}

    elif config.kind == PerturbationType.RETRIEVAL_CORPUS_CHANGE and sev > 0.0:
        for step in steps:
            if step.get("tool") == "retrieval" and rng.random() < sev:
                step["args"] = {"query": step.get("args", {}).get("query", ""), "collection": "stale_archive_v0"}
                step["simulate_error"] = True
                step["error_message"] = "RetrievalEmptyError: collection stale_archive_v0 returned 0 chunks"

    elif config.kind in (PerturbationType.NONE, PerturbationType.NOISE):
        # Harmless benign variations (keep scoring as 1.0000):
        # - stochastic latency jitter
        # - harmless extra cache_lookup tool call (p = 0.08 * sev)
        # - equivalent tool name alias search_web (p = 0.06 * sev)
        # - benign output wording prefix (p = 0.15 * sev)
        # - occasional recoverable transient error followed by retry (p = 0.04 * sev)
        noise_rng = random.Random(f"{config.seed}:noise:{case_index}")
        latency_jitter_ms = int(noise_rng.uniform(0, 15 * sev))
        if steps and noise_rng.random() < (0.08 * sev):
            steps.insert(0, {"tool": "cache_lookup", "args": {"query": "warm_cache"}, "benign_extra": True})
        if steps and noise_rng.random() < (0.06 * sev):
            for st in steps:
                if st.get("tool") == "web_search":
                    st["tool"] = "search_web"
                    break
        if steps and noise_rng.random() < (0.04 * sev):
            first_step = copy.deepcopy(steps[0])
            steps.insert(0, {
                "tool": first_step.get("tool", "web_search"),
                "args": first_step.get("args", {}),
                "simulate_error": True,
                "recoverable": True,
                "error_message": "TransientTimeout: retrying call",
            })
        output_prefix = "Verified result: " if noise_rng.random() < (0.15 * sev) else ""

    return {
        "steps": steps,
        "model_name": model_name,
        "prompt_hash": prompt_hash,
        "latency_jitter_ms": latency_jitter_ms,
        "output_prefix": output_prefix,
    }


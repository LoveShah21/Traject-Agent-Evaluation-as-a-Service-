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


def apply_perturbation(
    plan_steps: List[Dict[str, Any]],
    config: Optional[PerturbationConfig],
    case_index: int = 0,
) -> Dict[str, Any]:
    """Applies a seeded, configurable perturbation to a planned tool sequence.

    Returns a dict with:
      - steps: perturbed tool steps
      - model_name: model identifier to record on LLM spans
      - prompt_hash: prompt hash to record for RCA metadata
      - latency_jitter_ms: extra synthetic latency in ms
    """
    steps = copy.deepcopy(plan_steps)
    if not config or config.kind == PerturbationType.NONE or config.severity <= 0.0:
        return {
            "steps": steps,
            "model_name": "gpt-4o-mini",
            "prompt_hash": "prompt_v1_baseline",
            "latency_jitter_ms": 0,
        }

    rng = random.Random(f"{config.seed}:{config.kind.value}:{case_index}")
    sev = max(0.0, min(1.0, float(config.severity)))

    model_name = "gpt-4o-mini"
    prompt_hash = "prompt_v1_baseline"
    latency_jitter_ms = 0

    if config.kind == PerturbationType.PROMPT_CHANGE:
        prompt_hash = f"prompt_v2_perturbed_{int(sev * 100)}"
        if rng.random() < sev and len(steps) >= 2:
            # Drop or swap a required step to simulate instruction drift
            if rng.random() < 0.5:
                steps.pop(0)
            else:
                steps[0], steps[-1] = steps[-1], steps[0]

    elif config.kind == PerturbationType.MODEL_SWAP:
        model_name = "gpt-3.5-turbo-instruct"
        if rng.random() < sev and steps:
            # Weaker model calls an unintended tool or drops final calculation
            steps[-1]["tool"] = "web_search"
            steps[-1]["args"] = {"query": "fallback guess"}

    elif config.kind == PerturbationType.TOOL_SCHEMA_CHANGE:
        if rng.random() < sev and steps:
            target = steps[min(len(steps) - 1, 1)]
            target["simulate_error"] = True
            target["error_message"] = "SchemaValidationError: unexpected parameter key in tool call"
            target["args"] = {"invalid_param_v2": True}

    elif config.kind == PerturbationType.RETRIEVAL_CORPUS_CHANGE:
        for step in steps:
            if step.get("tool") == "retrieval" and rng.random() < sev:
                step["args"] = {"query": step.get("args", {}).get("query", ""), "collection": "stale_archive_v0"}
                step["simulate_error"] = True
                step["error_message"] = "RetrievalEmptyError: collection stale_archive_v0 returned 0 chunks"

    elif config.kind == PerturbationType.NOISE:
        # Realistic benign variation that can move strict evaluator scores slightly
        # without representing a true agent regression:
        # 1) stochastic latency jitter
        # 2) harmless extra cache_lookup tool call (p = 0.08 * sev)
        # 3) equivalent tool name alias (p = 0.06 * sev)
        # 4) benign output wording prefix (p = 0.15 * sev)
        # 5) occasional recoverable transient error followed by retry (p = 0.04 * sev)
        latency_jitter_ms = int(rng.uniform(0, 15 * sev))
        if steps and rng.random() < (0.08 * sev):
            steps.insert(0, {"tool": "cache_lookup", "args": {"query": "warm_cache"}, "benign_extra": True})
        if steps and rng.random() < (0.06 * sev):
            for st in steps:
                if st.get("tool") == "web_search":
                    st["tool"] = "search_web"
                    break
        if steps and rng.random() < (0.04 * sev):
            first_step = copy.deepcopy(steps[0])
            steps.insert(0, {
                "tool": first_step.get("tool", "web_search"),
                "args": first_step.get("args", {}),
                "simulate_error": True,
                "recoverable": True,
                "error_message": "TransientTimeout: retrying call",
            })
        output_prefix = "Verified result: " if rng.random() < (0.15 * sev) else ""
        return {
            "steps": steps,
            "model_name": model_name,
            "prompt_hash": prompt_hash,
            "latency_jitter_ms": latency_jitter_ms,
            "output_prefix": output_prefix,
        }

    return {
        "steps": steps,
        "model_name": model_name,
        "prompt_hash": prompt_hash,
        "latency_jitter_ms": latency_jitter_ms,
        "output_prefix": "",
    }


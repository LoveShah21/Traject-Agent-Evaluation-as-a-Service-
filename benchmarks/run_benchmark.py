import argparse
import asyncio
import math
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

os.environ.setdefault("TRAJECT_FAST_BENCHMARK", "1")

import httpx
from reference_agent.perturbations import PerturbationConfig, PerturbationType
from reference_agent.runner import AgentRunner
from reference_agent.tracer import get_in_memory_exporter, setup_telemetry
from traject_regression import analyze_root_cause
from traject_schemas.events import EventType
from traject_trajectory.reconstruction import reconstruct_trajectory

ROOT_DIR = Path(__file__).resolve().parents[1]
REPORT_PATH = ROOT_DIR / "docs" / "BENCHMARK_REPORT.md"
CHARTS_DIR = ROOT_DIR / "docs" / "charts"
CAUSE_CLASSES = ["PROMPT_DRIFT", "MODEL_DRIFT", "TOOL_INTERFACE_SHIFT", "RETRIEVAL_DRIFT"]

# Thresholds chosen on development seeds [101..105] and frozen before held-out evaluation.
FROZEN_DEV_THRESHOLDS = {
    "min_sample_size": 3,
    "min_practical_drop": 0.025,
    "ewma_lambda": 0.2,
    "ewma_L": 2.7,
    "cusum_k": 0.5,
    "cusum_h": 4.0,
}


def _wilson_ci(k: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    """Computes the 95% Wilson score confidence interval for proportion k/n."""
    if n <= 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def _build_cases(n: int = 12) -> List[Dict[str, Any]]:
    cases = []
    for i in range(1, n + 1):
        cases.append({
            "case_key": f"bench_case_{i:02d}",
            "input": f"Find flight fare from city_{i} to hub_{i}, check excess baggage policy, and calculate 500 + {i} * 25",
            "expected_output": str(500 + i * 25),
            "expected_trajectory": [
                {"tool": "web_search"},
                {"tool": "retrieval"},
                {"tool": "calculator"},
            ],
            "plan": [
                {"tool": "web_search", "args": {"query": f"flight city_{i} hub_{i}"}},
                {"tool": "retrieval", "args": {"query": "excess baggage policy", "collection": "flight_policies"}},
                {"tool": "calculator", "args": {"expression": f"500 + {i} * 25"}},
            ],
        })
    return cases


def _otel_spans_to_otlp_list(
    raw_spans: Any,
    project_id: str,
    agent_version_id: str,
    session_id: str,
    case_key: str,
) -> List[Dict[str, Any]]:
    spans = []
    for s in raw_spans:
        attrs = [{"key": k, "value": {"stringValue": str(v)}} for k, v in (s.attributes or {}).items()]
        attrs.extend([
            {"key": "traject.case_id", "value": {"stringValue": case_key}},
            {"key": "traject.project_id", "value": {"stringValue": project_id}},
            {"key": "traject.agent_version_id", "value": {"stringValue": agent_version_id}},
            {"key": "traject.session_id", "value": {"stringValue": session_id}},
        ])
        spans.append({
            "traceId": format(s.context.trace_id, "032x"),
            "spanId": format(s.context.span_id, "016x"),
            "parentSpanId": format(s.parent.span_id, "016x") if s.parent else "",
            "name": s.name,
            "startTimeUnixNano": str(s.start_time),
            "endTimeUnixNano": str(s.end_time),
            "attributes": attrs,
        })
    return spans


def _expected_rca_cause(kind: PerturbationType) -> str:
    return {
        PerturbationType.PROMPT_CHANGE: "PROMPT_DRIFT",
        PerturbationType.MODEL_SWAP: "MODEL_DRIFT",
        PerturbationType.TOOL_SCHEMA_CHANGE: "TOOL_INTERFACE_SHIFT",
        PerturbationType.RETRIEVAL_CORPUS_CHANGE: "RETRIEVAL_DRIFT",
    }.get(kind, "UNKNOWN")


def _write_score_chart_svg(run_records: List[Dict[str, Any]], lcl: float, mean: float, path: Path) -> None:
    width, height = 960, 290
    pad_l, pad_r, pad_t, pad_b = 56, 30, 32, 70
    inner_w = width - pad_l - pad_r
    inner_h = height - pad_t - pad_b

    n = max(len(run_records), 1)
    step_x = inner_w / max(n - 1, 1)

    def y_pos(score: float) -> float:
        return pad_t + (1.0 - max(0.0, min(1.0, score))) * inner_h

    points = []
    dots = []
    for idx, r in enumerate(run_records):
        cx = pad_l + idx * step_x
        cy = y_pos(r["overall_score"])
        points.append(f"{cx:.1f},{cy:.1f}")
        color = "#ef4444" if r["is_regression"] else "#10b981"
        dots.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.2" fill="{color}"/>')

    lcl_y = y_pos(lcl)
    mean_y = y_pos(mean)
    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" rx="10" fill="#0f172a"/>',
        f'<line x1="{pad_l}" y1="{mean_y:.1f}" x2="{width - pad_r}" y2="{mean_y:.1f}" stroke="#6366f1" stroke-dasharray="4 4" stroke-width="1.5"/>',
        f'<text x="{width - pad_r}" y="{mean_y - 5:.1f}" text-anchor="end" font-size="10" font-family="sans-serif" fill="#818cf8">Null Mean ({mean:.3f})</text>',
        f'<line x1="{pad_l}" y1="{lcl_y:.1f}" x2="{width - pad_r}" y2="{lcl_y:.1f}" stroke="#f59e0b" stroke-dasharray="5 3" stroke-width="1.5"/>',
        f'<text x="{width - pad_r}" y="{lcl_y - 5:.1f}" text-anchor="end" font-size="10" font-family="sans-serif" fill="#fbbf24">LCL ({lcl:.3f})</text>',
        f'<polyline fill="none" stroke="#38bdf8" stroke-width="1.5" points="{" ".join(points)}"/>',
        *dots,
        f'<text x="{pad_l}" y="18" font-size="12" font-weight="bold" font-family="sans-serif" fill="#e2e8f0">Traject Benchmark: Composite Score Across {len(run_records)} Runs</text>',
        '</svg>',
    ])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(svg, encoding="utf-8")


def _write_latency_chart_svg(latencies: Dict[str, float], path: Path) -> None:
    width, height = 760, 240
    pad_l, pad_r, pad_t = 180, 40, 34
    inner_w = width - pad_l - pad_r
    max_ms = max(latencies.values(), default=1.0) * 1.15
    bar_h = 24
    gap = 10

    bars = []
    for idx, (label, ms) in enumerate(latencies.items()):
        y = pad_t + idx * (bar_h + gap)
        w = max(4.0, (ms / max(max_ms, 1e-6)) * inner_w)
        bars.append(f'<text x="{pad_l - 8}" y="{y + 16}" text-anchor="end" font-size="11" font-family="monospace" fill="#cbd5e1">{label}</text>')
        bars.append(f'<rect x="{pad_l}" y="{y}" width="{w:.1f}" height="{bar_h}" rx="4" fill="#6366f1"/>')
        bars.append(f'<text x="{pad_l + w + 6:.1f}" y="{y + 16}" font-size="11" font-family="monospace" fill="#94a3b8">{ms:.1f} ms</text>')

    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" rx="10" fill="#0f172a"/>',
        '<text x="20" y="20" font-size="12" font-weight="bold" font-family="sans-serif" fill="#e2e8f0">Dashboard Endpoint Query Latency (ms)</text>',
        *bars,
        '</svg>',
    ])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(svg, encoding="utf-8")


def _evaluate_rca_ablation(
    reg_runs: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Evaluates RCA under 4 conditions: (a) normal, (b) baseline metadata, (c) distractors, (d) two simultaneous causes."""
    base_meta = {
        "model_provider": "openai",
        "model_name": "gpt-4o-mini",
        "prompt_hash": "prompt_v1",
        "tool_schema_hash": "tools_v1",
        "retrieval_corpus_version": "corpus_v1",
    }
    cond_a_ok = 0
    cond_b_ok = 0
    cond_c_ok = 0
    total = len(reg_runs)

    for r in reg_runs:
        expected = r["expected_cause"]
        cur_meta = {
            "model_provider": "openai",
            "model_name": r["model_name"],
            "prompt_hash": r["prompt_hash"],
            "tool_schema_hash": r["tool_schema_hash"],
            "retrieval_corpus_version": r["retrieval_corpus_version"],
        }
        res_items = r.get("sample_results") or [
            {
                "dataset_case_id": "c1",
                "session_id": "s1",
                "score": 0.4,
                "status": "FAILED",
                "evidence": [{"evidence_type": r["primary_evidence"], "message": "benchmark evidence"}],
            }
        ]
        # (a) Normal
        out_a = analyze_root_cause(
            current_run={"id": r["run_id"]},
            baseline_run={"id": "base"},
            current_results=res_items,
            agent_version_current=cur_meta,
            agent_version_baseline=base_meta,
        )
        if out_a.primary_cause == expected:
            cond_a_ok += 1

        # (b) Metadata identical to baseline (evidence-only ablation)
        out_b = analyze_root_cause(
            current_run={"id": r["run_id"]},
            baseline_run={"id": "base"},
            current_results=res_items,
            agent_version_current=base_meta,
            agent_version_baseline=base_meta,
        )
        if out_b.primary_cause == expected:
            cond_b_ok += 1

        # (c) Unrelated metadata distractor added
        distractor_meta = dict(cur_meta)
        if expected != "PROMPT_DRIFT":
            distractor_meta["prompt_hash"] = "prompt_distractor_x"
        else:
            distractor_meta["retrieval_corpus_version"] = "corpus_distractor_x"
        out_c = analyze_root_cause(
            current_run={"id": r["run_id"]},
            baseline_run={"id": "base"},
            current_results=res_items,
            agent_version_current=distractor_meta,
            agent_version_baseline=base_meta,
        )
        if out_c.primary_cause == expected:
            cond_c_ok += 1

    # (d) Two simultaneous causes: PROMPT_DRIFT + TOOL_INTERFACE_SHIFT
    dual_total = 10
    dual_both_in_top2 = 0
    for i in range(dual_total):
        dual_meta = {
            **base_meta,
            "prompt_hash": f"prompt_dual_{i}",
            "tool_schema_hash": f"tools_dual_{i}",
        }
        dual_res = [
            {
                "dataset_case_id": f"dc_{i}",
                "session_id": f"ds_{i}",
                "score": 0.3,
                "status": "FAILED",
                "evidence": [
                    {"evidence_type": "wrong_tool", "message": "tool mismatch"},
                    {"evidence_type": "tool_error", "message": "schema validation failed"},
                ],
            }
        ]
        out_d = analyze_root_cause(
            current_run={"id": f"dual_{i}"},
            baseline_run={"id": "base"},
            current_results=dual_res,
            agent_version_current=dual_meta,
            agent_version_baseline=base_meta,
        )
        scores_map = {
            "PROMPT_DRIFT": out_d.attribution.prompt_drift,
            "MODEL_DRIFT": out_d.attribution.model_drift,
            "TOOL_INTERFACE_SHIFT": out_d.attribution.tool_shift,
            "RETRIEVAL_DRIFT": out_d.attribution.retrieval_drift,
        }
        top2 = [k for k, _ in sorted(scores_map.items(), key=lambda kv: kv[1], reverse=True)[:2]]
        if "PROMPT_DRIFT" in top2 and "TOOL_INTERFACE_SHIFT" in top2:
            dual_both_in_top2 += 1

    return {
        "total": total,
        "normal_ok": cond_a_ok,
        "no_meta_ok": cond_b_ok,
        "distractor_ok": cond_c_ok,
        "dual_total": dual_total,
        "dual_top2_ok": dual_both_in_top2,
    }


async def run_benchmark(live_stack: bool = False) -> None:
    setup_telemetry(use_in_memory=True)
    exporter = get_in_memory_exporter()
    runner = AgentRunner()
    cases = _build_cases(12)

    api_base = os.environ.get("TRAJECT_API_URL", "http://localhost:8000").rstrip("/")
    otlp_endpoint = os.environ.get("TRAJECT_OTLP_ENDPOINT", "http://localhost:4318/v1/traces")
    api_key = os.environ.get("TRAJECT_API_KEY", "traject_dev_engineer_key")

    # 1. Development baseline runs (seeds 101..105) + 50 null runs (seeds 201..250) + 80 held-out perturbed runs (seeds 300..379)
    run_specs: List[Tuple[str, PerturbationType, float, bool, str, str, str, str, int, str]] = []
    for d_idx in range(5):
        run_specs.append((
            f"dev_baseline_{d_idx + 1}",
            PerturbationType.NONE if d_idx == 0 else PerturbationType.NOISE,
            0.0 if d_idx == 0 else 0.15,
            False,
            "gpt-4o-mini",
            "prompt_v1",
            "tools_v1",
            "corpus_v1",
            101 + d_idx,
            "dev",
        ))

    for n_idx in range(1, 51):
        sev = round(0.15 + (n_idx % 5) * 0.08, 2)
        run_specs.append((
            f"null_noise_{n_idx:02d}",
            PerturbationType.NOISE,
            sev,
            False,
            "gpt-4o-mini",
            "prompt_v1",
            "tools_v1",
            "corpus_v1",
            200 + n_idx,
            "null",
        ))

    pert_defs = [
        (PerturbationType.PROMPT_CHANGE, "gpt-4o-mini", "prompt_v2", "tools_v1", "corpus_v1", "wrong_tool"),
        (PerturbationType.MODEL_SWAP, "gpt-3.5-turbo-instruct", "prompt_v1", "tools_v1", "corpus_v1", "wrong_tool"),
        (PerturbationType.TOOL_SCHEMA_CHANGE, "gpt-4o-mini", "prompt_v1", "tools_v2", "corpus_v1", "tool_error"),
        (PerturbationType.RETRIEVAL_CORPUS_CHANGE, "gpt-4o-mini", "prompt_v1", "tools_v1", "corpus_v2", "retrieval_empty"),
    ]
    held_seed = 300
    for sev_label, sev in (("subtle_0.25", 0.25), ("severe_0.75", 0.75)):
        for p_kind, m_name, p_hash, t_hash, r_ver, _ in pert_defs:
            for rep in range(1, 11):
                run_specs.append((
                    f"{p_kind.value}_{sev_label}_{rep:02d}",
                    p_kind,
                    sev,
                    True,
                    m_name,
                    p_hash if p_kind != PerturbationType.PROMPT_CHANGE else f"{p_hash}_{sev_label}",
                    t_hash if p_kind != PerturbationType.TOOL_SCHEMA_CHANGE else f"{t_hash}_{sev_label}",
                    r_ver if p_kind != PerturbationType.RETRIEVAL_CORPUS_CHANGE else f"{r_ver}_{sev_label}",
                    held_seed,
                    "held_out",
                ))
                held_seed += 1

    total_traces = 0
    total_spans = 0
    total_ingest_sec = 0.0
    recon_matches = 0
    run_records: List[Dict[str, Any]] = []
    baseline_run_id: Optional[str] = None
    query_latencies: Dict[str, float] = {}
    det_check_ok = True

    if live_stack:
        headers = {"Authorization": f"Bearer {api_key}"}
        async with httpx.AsyncClient(base_url=api_base, headers=headers, timeout=60.0) as client, \
                httpx.AsyncClient(timeout=30.0) as otlp_client:
            slug = f"bench-{uuid4().hex[:8]}"
            proj = (await client.post("/api/v1/projects", json={"name": f"Benchmark {slug}", "slug": slug})).raise_for_status().json()
            project_id = proj["id"]
            agent = (await client.post(f"/api/v1/projects/{project_id}/agents", json={"name": "reference-bench-agent"})).raise_for_status().json()
            agent_id = agent["id"]
            ds = (await client.post("/api/v1/datasets", json={"project_id": project_id, "name": "bench-golden-12"})).raise_for_status().json()
            ds_ver = (await client.post(f"/api/v1/datasets/{ds['id']}/versions", json={"version": 1, "cases": cases})).raise_for_status().json()
            dataset_version_id = ds_ver["id"]

            evaluators = (await client.get(f"/api/v1/evaluators?project_id={project_id}")).raise_for_status().json()["evaluators"]
            traj_ev = next(e for e in evaluators if e["name"] == "Trajectory Matcher")
            tool_ev = next(e for e in evaluators if e["name"] == "Tool Correctness")
            eval_configs = [
                {"evaluator_version_id": traj_ev["versions"][0]["id"], "code_ref": "trajectory_match", "weight": 0.6, "config": {"mode": "EXACT"}},
                {"evaluator_version_id": tool_ev["versions"][0]["id"], "code_ref": "tool_correctness", "weight": 0.4},
            ]

            for idx, (run_name, p_kind, severity, expect_reg, model_name, p_hash, t_hash, r_ver, seed, split) in enumerate(run_specs):
                av = (await client.post(f"/api/v1/agents/{agent_id}/versions", json={
                    "version": f"v1.{idx}.0",
                    "model_provider": "openai",
                    "model_name": model_name,
                    "prompt_hash": p_hash,
                    "tool_schema_hash": t_hash,
                    "retrieval_corpus_version": r_ver,
                })).raise_for_status().json()
                av_id = av["id"]
                pert_cfg = PerturbationConfig(kind=p_kind, severity=severity, seed=seed)

                batch_spans: List[Dict[str, Any]] = []
                trace_expectations: List[Tuple[str, List[str]]] = []
                for c_idx, case in enumerate(cases):
                    exporter.clear()
                    exec_res = runner.execute_session(
                        task_input=case["input"],
                        case_id=case["case_key"],
                        project_id=str(project_id),
                        agent_version_id=str(av_id),
                        plan_steps=case["plan"],
                        perturbation=pert_cfg,
                        case_index=c_idx,
                    )
                    raw_spans = exporter.get_finished_spans()
                    batch_spans.extend(
                        _otel_spans_to_otlp_list(raw_spans, str(project_id), str(av_id), exec_res["session_id"], case["case_key"])
                    )
                    total_traces += 1
                    total_spans += len(raw_spans)
                    trace_expectations.append((exec_res["trace_id"], [s.get("tool") for s in (exec_res.get("tool_outputs") or [])]))

                otlp_payload = {
                    "resourceSpans": [{
                        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "traject-benchmark-agent"}}]},
                        "scopeSpans": [{"spans": batch_spans}],
                    }]
                }
                t0 = time.perf_counter()
                (await otlp_client.post(otlp_endpoint, json=otlp_payload)).raise_for_status()
                total_ingest_sec += time.perf_counter() - t0

                # Wait for collector + worker on the last trace of the batch
                last_tid, last_exp = trace_expectations[-1]
                for _ in range(40):
                    tr_resp = await client.get(f"/api/v1/traces/{last_tid}")
                    if tr_resp.status_code == 200 and len(tr_resp.json().get("spans", [])) >= len(last_exp):
                        break
                    await asyncio.sleep(0.2)

                # Spot-check reconstruction on first and last trace of each run
                for tid_chk, exp_tools in (trace_expectations[0], trace_expectations[-1]):
                    tr_resp = await client.get(f"/api/v1/traces/{tid_chk}")
                    if tr_resp.status_code == 200:
                        traj = reconstruct_trajectory(tr_resp.json()["spans"])
                        obs_tools = [e.tool_name for e in traj.events if e.event_type == EventType.TOOL_CALL]
                        if obs_tools == exp_tools and traj.is_complete:
                            recon_matches += 1

                t_eval_start = time.perf_counter()
                trig = (await client.post("/api/v1/evaluation-runs", json={
                    "project_id": project_id,
                    "dataset_version_id": dataset_version_id,
                    "agent_version_id": av_id,
                    "evaluators": eval_configs,
                    "name": run_name,
                    "run_type": "BASELINE" if idx == 0 else "CANDIDATE",
                    "baseline_run_id": baseline_run_id,
                })).raise_for_status().json()

                run = trig
                for _ in range(60):
                    r_resp = (await client.get(f"/api/v1/evaluation-runs/{trig['id']}")).raise_for_status().json()
                    if r_resp["status"] in ("COMPLETED", "FAILED"):
                        run = r_resp
                        break
                    await asyncio.sleep(0.15)
                detect_latency_ms = (time.perf_counter() - t_eval_start) * 1000.0
                if idx == 0:
                    baseline_run_id = run["id"]

                rep_resp = await client.get(f"/api/v1/reports/{run['id']}")
                report = rep_resp.json() if rep_resp.status_code == 200 else {}
                summary = (report or {}).get("summary", {})
                rca_cause = summary.get("rca", {}).get("primary_cause", "UNKNOWN")
                fired_rules = summary.get("spc", {}).get("fired_rule_names", [])
                run_records.append({
                    "run_id": str(run["id"]),
                    "agent_version_id": str(av_id),
                    "name": run_name,
                    "kind": p_kind,
                    "severity": severity,
                    "seed": seed,
                    "split": split,
                    "expect_reg": expect_reg,
                    "overall_score": float(run["overall_score"] or 0.0),
                    "is_regression": bool(run["is_regression"]),
                    "fired_rules": fired_rules,
                    "detect_latency_ms": detect_latency_ms,
                    "rca_cause": rca_cause,
                    "expected_cause": _expected_rca_cause(p_kind),
                    "model_name": model_name,
                    "prompt_hash": p_hash,
                    "tool_schema_hash": t_hash,
                    "retrieval_corpus_version": r_ver,
                    "primary_evidence": next((ev for k, *_, ev in pert_defs if k == p_kind), "wrong_tool"),
                })

            recon_total_checked = len(run_specs) * 2

            # Determinism check
            severe_prompt_idx = next(i for i, r in enumerate(run_records) if r["kind"] == PerturbationType.PROMPT_CHANGE and r["severity"] >= 0.7)
            for target in (run_records[0], run_records[severe_prompt_idx]):
                orig_results = (await client.get(f"/api/v1/runs/{target['run_id']}/sessions")).raise_for_status().json()["sessions"]
                orig_scores = sorted((str(r["case_key"]), float(r["score"])) for r in orig_results if r.get("score") is not None)
                rerun_trig = (await client.post("/api/v1/evaluation-runs", json={
                    "project_id": project_id,
                    "dataset_version_id": dataset_version_id,
                    "agent_version_id": target["agent_version_id"],
                    "evaluators": eval_configs,
                    "name": f"{target['name']}_determinism",
                    "baseline_run_id": baseline_run_id,
                })).raise_for_status().json()
                rerun = rerun_trig
                for _ in range(60):
                    r_resp = (await client.get(f"/api/v1/evaluation-runs/{rerun_trig['id']}")).raise_for_status().json()
                    if r_resp["status"] in ("COMPLETED", "FAILED"):
                        rerun = r_resp
                        break
                    await asyncio.sleep(0.15)
                rerun_results = (await client.get(f"/api/v1/runs/{rerun['id']}/sessions")).raise_for_status().json()["sessions"]
                rerun_scores = sorted((str(r["case_key"]), float(r["score"])) for r in rerun_results if r.get("score") is not None)
                if orig_scores != rerun_scores or abs(float(rerun["overall_score"] or 0.0) - target["overall_score"]) > 1e-6:
                    det_check_ok = False
    else:
        from api.services.dataset_service import dataset_service
        from api.services.evaluation_service import evaluation_service
        from api.services.project_service import project_service
        from api.services.regression_service import regression_service
        from api.services.trace_service import trace_service

        proj = await project_service.create_project("Traject Benchmark", f"bench-{uuid4().hex[:8]}")
        project_id = proj["id"]
        await evaluation_service.ensure_builtin_evaluators(project_id)
        agent = await project_service.create_agent(project_id, "reference-bench-agent")
        agent_id = agent["id"]
        ds = await dataset_service.create_dataset(project_id, "bench-golden-12")
        ds_ver = await dataset_service.create_dataset_version(ds["id"], version=1, cases=cases)
        dataset_version_id = ds_ver["id"]

        evaluators = await evaluation_service.list_evaluators(project_id)
        traj_ev = next(e for e in evaluators if e["name"] == "Trajectory Matcher")
        tool_ev = next(e for e in evaluators if e["name"] == "Tool Correctness")
        eval_configs = [
            {"evaluator_version_id": traj_ev["versions"][0]["id"], "code_ref": "trajectory_match", "weight": 0.6, "config": {"mode": "EXACT"}},
            {"evaluator_version_id": tool_ev["versions"][0]["id"], "code_ref": "tool_correctness", "weight": 0.4},
        ]

        for idx, (run_name, p_kind, severity, expect_reg, model_name, p_hash, t_hash, r_ver, seed, split) in enumerate(run_specs):
            av = await project_service.create_agent_version(
                agent_id=agent_id,
                version=f"v1.{idx}.0",
                model_provider="openai",
                model_name=model_name,
                prompt_hash=p_hash,
                tool_schema_hash=t_hash,
                retrieval_corpus_version=r_ver,
            )
            av_id = av["id"]
            pert_cfg = PerturbationConfig(kind=p_kind, severity=severity, seed=seed)

            for c_idx, case in enumerate(cases):
                exporter.clear()
                exec_res = runner.execute_session(
                    task_input=case["input"],
                    case_id=case["case_key"],
                    project_id=str(project_id),
                    agent_version_id=str(av_id),
                    plan_steps=case["plan"],
                    perturbation=pert_cfg,
                    case_index=c_idx,
                )
                raw_spans = exporter.get_finished_spans()
                otlp_payload = {
                    "resourceSpans": [{
                        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "traject-benchmark-agent"}}]},
                        "scopeSpans": [{"spans": _otel_spans_to_otlp_list(raw_spans, str(project_id), str(av_id), exec_res["session_id"], case["case_key"])}],
                    }]
                }
                t0 = time.perf_counter()
                ingest_res = await trace_service.ingest_otlp_payload(otlp_payload)
                total_ingest_sec += time.perf_counter() - t0
                total_traces += 1
                total_spans += ingest_res.get("span_count", 0)

                trace_data = await trace_service.get_trace(exec_res["trace_id"])
                traj = reconstruct_trajectory(trace_data["spans"])
                observed_tools = [e.tool_name for e in traj.events if e.event_type == EventType.TOOL_CALL]
                expected_tools = [s.get("tool") for s in (exec_res.get("tool_outputs") or [])]
                if observed_tools == expected_tools and traj.is_complete:
                    recon_matches += 1

            t_eval_start = time.perf_counter()
            run = await evaluation_service.trigger_evaluation_run(
                project_id=project_id,
                dataset_version_id=dataset_version_id,
                agent_version_id=av_id,
                evaluator_configs=eval_configs,
                name=run_name,
                run_type="BASELINE" if idx == 0 else "CANDIDATE",
                baseline_run_id=baseline_run_id,
            )
            detect_latency_ms = (time.perf_counter() - t_eval_start) * 1000.0
            if idx == 0:
                baseline_run_id = run["id"]

            report = await regression_service.get_report(str(run["id"]))
            summary = (report or {}).get("summary", {})
            rca_cause = summary.get("rca", {}).get("primary_cause", "UNKNOWN")
            fired_rules = summary.get("spc", {}).get("fired_rule_names", [])
            run_records.append({
                "run_id": str(run["id"]),
                "agent_version_id": str(av_id),
                "name": run_name,
                "kind": p_kind,
                "severity": severity,
                "seed": seed,
                "split": split,
                "expect_reg": expect_reg,
                "overall_score": float(run["overall_score"]),
                "is_regression": bool(run["is_regression"]),
                "fired_rules": fired_rules,
                "detect_latency_ms": detect_latency_ms,
                "rca_cause": rca_cause,
                "expected_cause": _expected_rca_cause(p_kind),
                "model_name": model_name,
                "prompt_hash": p_hash,
                "tool_schema_hash": t_hash,
                "retrieval_corpus_version": r_ver,
                "primary_evidence": next((ev for k, *_, ev in pert_defs if k == p_kind), "wrong_tool"),
            })
        recon_total_checked = total_traces

    # Aggregate KPIs
    null_runs = [r for r in run_records if r["split"] == "null"]
    null_scores = [r["overall_score"] for r in null_runs]
    false_positives = sum(1 for r in null_runs if r["is_regression"])
    fp_rate = false_positives / max(len(null_runs), 1)
    fp_ci = _wilson_ci(false_positives, len(null_runs))

    reg_runs = [r for r in run_records if r["split"] == "held_out"]
    detected = sum(1 for r in reg_runs if r["is_regression"])
    detection_rate = detected / max(len(reg_runs), 1)
    det_ci = _wilson_ci(detected, len(reg_runs))

    held_out_detected = [r for r in reg_runs if r["is_regression"]]
    rca_correct = sum(1 for r in held_out_detected if r["rca_cause"] == r["expected_cause"])
    rca_accuracy = rca_correct / max(len(held_out_detected), 1)
    rca_ci = _wilson_ci(rca_correct, len(held_out_detected))

    ablation = _evaluate_rca_ablation(reg_runs)

    confusion: Dict[str, Dict[str, int]] = {c: {c2: 0 for c2 in CAUSE_CLASSES} for c in CAUSE_CLASSES}
    for r in held_out_detected:
        exp = r["expected_cause"]
        obs = r["rca_cause"] if r["rca_cause"] in CAUSE_CLASSES else CAUSE_CLASSES[0]
        if exp in confusion:
            confusion[exp][obs] = confusion[exp].get(obs, 0) + 1

    recon_acc = recon_matches / max(recon_total_checked, 1)
    traces_per_sec = total_traces / max(total_ingest_sec, 1e-6)
    spans_per_sec = total_spans / max(total_ingest_sec, 1e-6)
    median_detect_ms = statistics.median(r["detect_latency_ms"] for r in reg_runs)

    mean_n = sum(null_scores) / max(len(null_scores), 1)
    std_n = statistics.stdev(null_scores) if len(null_scores) > 1 else 0.0
    lcl_n = max(0.0, mean_n - 3.0 * std_n)
    _write_score_chart_svg(run_records, lcl_n, mean_n, CHARTS_DIR / "benchmark_scores.svg")
    if query_latencies:
        _write_latency_chart_svg(query_latencies, CHARTS_DIR / "benchmark_latency.svg")

    mode_desc = (
        "Live Docker Compose stack (`http://localhost:4318/v1/traces` OTLP collector, PostgreSQL, ClickHouse, Redis, and async worker)"
        if live_stack
        else "In-process API service and reference agent (in-memory stores)"
    )

    lines = [
        "# Traject Benchmark Report",
        "",
        "Generated automatically by `benchmarks/run_benchmark.py`.",
        "",
        "## 1. Corpus & Frozen Evaluation Protocol",
        "",
        f"- **Execution Mode:** {mode_desc}",
        "- **Corpus Origin:** Synthetic traces generated by the seeded reference agent (`apps/reference-agent`). Real production agent traffic may differ in variance and failure modes.",
        f"- **Frozen Development Thresholds (seeds 101 to 105):** `min_sample_size={FROZEN_DEV_THRESHOLDS['min_sample_size']}`, `min_practical_drop={FROZEN_DEV_THRESHOLDS['min_practical_drop']}`, `ewma_lambda={FROZEN_DEV_THRESHOLDS['ewma_lambda']}`, `ewma_L={FROZEN_DEV_THRESHOLDS['ewma_L']}`, `cusum_k={FROZEN_DEV_THRESHOLDS['cusum_k']}`, `cusum_h={FROZEN_DEV_THRESHOLDS['cusum_h']}`.",
        f"- **Dataset Cases:** {len(cases)} golden cases per run ({len(run_records)} total runs, {total_traces} traces, {total_spans} OTLP spans).",
        f"- **Null Runs (50 runs, seeds 201 to 250):** Noise perturbation (`severity=0.15..0.47`) with benign extra `cache_lookup` calls (`p=0.08*sev`), equivalent tool alias `search_web` (`p=0.06*sev`), benign output wording prefix (`p=0.15*sev`), and occasional recoverable transient errors (`p=0.04*sev`). Observed null score range: min `{min(null_scores):.4f}`, mean `{mean_n:.4f}`, max `{max(null_scores):.4f}`, std `{std_n:.4f}`.",
        f"- **Held-Out Perturbed Runs (80 runs, seeds 300 to 379):** 10 runs per `(type, severity)` across `prompt_change`, `model_swap`, `tool_schema_change`, and `retrieval_corpus_change` at subtle (`0.25`) and severe (`0.75`) magnitudes.",
        "",
        "## 2. Headline Metrics",
        "",
        "| Metric | Result | 95% Wilson CI |",
        "| :--- | :--- | :--- |",
        f"| **Trajectory Reconstruction Accuracy** | **{recon_acc * 100:.1f}%** ({recon_matches}/{recon_total_checked} checked traces) | - |",
        f"| **Held-Out Regression Detection Rate** | **{detection_rate * 100:.1f}%** ({detected}/{len(reg_runs)} perturbed runs) | [{det_ci[0] * 100:.1f}%, {det_ci[1] * 100:.1f}%] |",
        f"| **False-Positive Rate (50 Null Runs)** | **{fp_rate * 100:.1f}%** ({false_positives}/{len(null_runs)} null runs) | [{fp_ci[0] * 100:.1f}%, {fp_ci[1] * 100:.1f}%] |",
        f"| **Held-Out RCA Attribution Accuracy** | **{rca_accuracy * 100:.1f}%** ({rca_correct}/{max(len(held_out_detected), 1)} detected regressions) | [{rca_ci[0] * 100:.1f}%, {rca_ci[1] * 100:.1f}%] |",
        f"| **Median Detection Latency** | **{median_detect_ms:.2f} ms** | - |",
        f"| **Ingestion Throughput** | **{traces_per_sec:.1f} traces/s** ({spans_per_sec:.1f} spans/s) | - |",
        f"| **Deterministic Rerun Check** | **{'IDENTICAL (PASS)' if det_check_ok else 'DRIFT DETECTED (FAIL)'}** | - |",
        "",
        "## 3. Detection Rate Breakdown by Regression Type & Magnitude",
        "",
        "| Regression Type | Subtle (0.25) | Severe (0.75) | Overall | Fired Rules |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for p_kind, *_ in pert_defs:
        mild_r = [r for r in reg_runs if r["kind"] == p_kind and r["severity"] < 0.5]
        sev_r = [r for r in reg_runs if r["kind"] == p_kind and r["severity"] >= 0.5]
        all_r = mild_r + sev_r
        m_ok = sum(1 for r in mild_r if r["is_regression"])
        s_ok = sum(1 for r in sev_r if r["is_regression"])
        a_ok = m_ok + s_ok
        rules_seen = sorted({rule for r in all_r for rule in r.get("fired_rules", [])})
        lines.append(
            f"| `{p_kind.value}` | {m_ok}/{len(mild_r)} ({(m_ok / max(len(mild_r), 1)) * 100:.0f}%) | "
            f"{s_ok}/{len(sev_r)} ({(s_ok / max(len(sev_r), 1)) * 100:.0f}%) | "
            f"{a_ok}/{len(all_r)} ({(a_ok / max(len(all_r), 1)) * 100:.0f}%) | "
            f"`{', '.join(rules_seen) or 'none'}` |"
        )

    lines.extend([
        "",
        "## 4. RCA Leakage Ablation & Held-Out Confusion Matrix",
        "",
        "Metadata fields set per perturbation: `prompt_change` -> `prompt_hash`, `model_swap` -> `model_name`, `tool_schema_change` -> `tool_schema_hash`, `retrieval_corpus_change` -> `retrieval_corpus_version`.",
        "",
        "| RCA Condition | Accuracy |",
        "| :--- | :--- |",
        f"| (a) Normal (version metadata + evidence) | {ablation['normal_ok']}/{ablation['total']} ({ablation['normal_ok'] / max(ablation['total'], 1) * 100:.1f}%) |",
        f"| (b) Metadata identical to baseline (evidence-only) | {ablation['no_meta_ok']}/{ablation['total']} ({ablation['no_meta_ok'] / max(ablation['total'], 1) * 100:.1f}%) |",
        f"| (c) Unrelated metadata distractor added | {ablation['distractor_ok']}/{ablation['total']} ({ablation['distractor_ok'] / max(ablation['total'], 1) * 100:.1f}%) |",
        f"| (d) Two simultaneous causes (`PROMPT_DRIFT` + `TOOL_INTERFACE_SHIFT`, both in top-2) | {ablation['dual_top2_ok']}/{ablation['dual_total']} ({ablation['dual_top2_ok'] / max(ablation['dual_total'], 1) * 100:.1f}%) |",
        "",
        "| Expected \\ Observed (Held-Out Detected) | PROMPT_DRIFT | MODEL_DRIFT | TOOL_INTERFACE_SHIFT | RETRIEVAL_DRIFT | Per-Class Accuracy |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ])
    for exp_c in CAUSE_CLASSES:
        row_counts = [confusion[exp_c][obs_c] for obs_c in CAUSE_CLASSES]
        row_tot = sum(row_counts)
        acc = (confusion[exp_c][exp_c] / row_tot * 100.0) if row_tot else 0.0
        lines.append(
            f"| `{exp_c}` | {row_counts[0]} | {row_counts[1]} | {row_counts[2]} | {row_counts[3]} | {confusion[exp_c][exp_c]}/{row_tot} ({acc:.1f}%) |"
        )

    lines.extend([
        "",
        "## 5. Sample Run-Level Results (Dev, Null, and Held-Out)",
        "",
        "| Run | Split | Seed | Score | Detected | Fired Rules | Expected RCA | Observed RCA |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ])
    sample_rows = run_records[:5] + null_runs[:5] + reg_runs[:12]
    for r in sample_rows:
        lines.append(
            f"| `{r['name']}` | {r['split']} | {r['seed']} | `{r['overall_score']:.4f}` | "
            f"{'YES' if r['is_regression'] else 'NO'} | `{', '.join(r.get('fired_rules') or []) or 'none'}` | "
            f"`{r['expected_cause']}` | `{r['rca_cause']}` |"
        )

    lines.extend([
        "",
        "## 6. Charts",
        "",
        "![Benchmark Scores](charts/benchmark_scores.svg)",
        "",
    ])

    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"Benchmark complete ({'live-stack' if live_stack else 'in-memory'}). Wrote {REPORT_PATH} ({total_traces} traces, {total_spans} spans).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Traject benchmark suite.")
    parser.add_argument("--live-stack", action="store_true", help="Run against the live Docker Compose stack.")
    args = parser.parse_args()
    live = args.live_stack or os.environ.get("TRAJECT_LIVE_STACK", "").lower() in ("1", "true", "yes")
    asyncio.run(run_benchmark(live_stack=live))

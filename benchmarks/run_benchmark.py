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

import httpx
from reference_agent.perturbations import PerturbationConfig, PerturbationType
from reference_agent.runner import AgentRunner
from reference_agent.tracer import get_in_memory_exporter, setup_telemetry
from traject_schemas.events import EventType
from traject_trajectory.reconstruction import reconstruct_trajectory

ROOT_DIR = Path(__file__).resolve().parents[1]
REPORT_PATH = ROOT_DIR / "docs" / "BENCHMARK_REPORT.md"
CHARTS_DIR = ROOT_DIR / "docs" / "charts"
CAUSE_CLASSES = ["PROMPT_DRIFT", "MODEL_DRIFT", "TOOL_INTERFACE_SHIFT", "RETRIEVAL_DRIFT"]


def _wilson_ci(k: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    """Computes the 95% Wilson score confidence interval for proportion k/n."""
    if n <= 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def _build_cases(n: int = 20) -> List[Dict[str, Any]]:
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


def _otel_to_otlp_payload(
    raw_spans: Any,
    project_id: str,
    agent_version_id: str,
    session_id: str,
    case_key: str,
) -> Dict[str, Any]:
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
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "traject-benchmark-agent"}}]},
                "scopeSpans": [{"spans": spans}],
            }
        ]
    }


def _expected_rca_cause(kind: PerturbationType) -> str:
    return {
        PerturbationType.PROMPT_CHANGE: "PROMPT_DRIFT",
        PerturbationType.MODEL_SWAP: "MODEL_DRIFT",
        PerturbationType.TOOL_SCHEMA_CHANGE: "TOOL_INTERFACE_SHIFT",
        PerturbationType.RETRIEVAL_CORPUS_CHANGE: "RETRIEVAL_DRIFT",
    }.get(kind, "UNKNOWN")


def _write_score_chart_svg(run_records: List[Dict[str, Any]], lcl: float, mean: float, path: Path) -> None:
    width, height = 920, 290
    pad_l, pad_r, pad_t, pad_b = 56, 30, 32, 74
    inner_w = width - pad_l - pad_r
    inner_h = height - pad_t - pad_b

    n = max(len(run_records), 1)
    step_x = inner_w / max(n - 1, 1)

    def y_pos(score: float) -> float:
        return pad_t + (1.0 - max(0.0, min(1.0, score))) * inner_h

    points = []
    dots = []
    labels = []
    for idx, r in enumerate(run_records):
        cx = pad_l + idx * step_x
        cy = y_pos(r["overall_score"])
        points.append(f"{cx:.1f},{cy:.1f}")
        color = "#ef4444" if r["is_regression"] else "#10b981"
        dots.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.5" fill="{color}" stroke="#0f172a" stroke-width="1.5"/>')
        if idx == 0 or idx % 2 == 0 or r["is_regression"]:
            labels.append(
                f'<text x="{cx:.1f}" y="{height - 16}" text-anchor="middle" font-size="9" '
                f'font-family="monospace" fill="#94a3b8" transform="rotate(-25 {cx:.1f} {height - 16})">{r["short_label"]}</text>'
            )

    lcl_y = y_pos(lcl)
    mean_y = y_pos(mean)
    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" rx="10" fill="#0f172a"/>',
        f'<line x1="{pad_l}" y1="{mean_y:.1f}" x2="{width - pad_r}" y2="{mean_y:.1f}" stroke="#6366f1" stroke-dasharray="4 4" stroke-width="1.5"/>',
        f'<text x="{width - pad_r}" y="{mean_y - 5:.1f}" text-anchor="end" font-size="10" font-family="sans-serif" fill="#818cf8">Baseline Mean ({mean:.2f})</text>',
        f'<line x1="{pad_l}" y1="{lcl_y:.1f}" x2="{width - pad_r}" y2="{lcl_y:.1f}" stroke="#f59e0b" stroke-dasharray="5 3" stroke-width="1.5"/>',
        f'<text x="{width - pad_r}" y="{lcl_y - 5:.1f}" text-anchor="end" font-size="10" font-family="sans-serif" fill="#fbbf24">LCL ({lcl:.2f})</text>',
        f'<polyline fill="none" stroke="#38bdf8" stroke-width="2" points="{" ".join(points)}"/>',
        *dots,
        *labels,
        f'<text x="{pad_l}" y="18" font-size="12" font-weight="bold" font-family="sans-serif" fill="#e2e8f0">Traject Benchmark: Composite Score Across Runs</text>',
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


async def run_benchmark(live_stack: bool = False) -> None:
    setup_telemetry(use_in_memory=True)
    exporter = get_in_memory_exporter()
    runner = AgentRunner()
    cases = _build_cases(20)

    api_base = os.environ.get("TRAJECT_API_URL", "http://localhost:8000").rstrip("/")
    otlp_endpoint = os.environ.get("TRAJECT_OTLP_ENDPOINT", "http://localhost:4318/v1/traces")
    api_key = os.environ.get("TRAJECT_API_KEY", "traject_dev_engineer_key")

    # 1 baseline + 10 null noise runs (natural variance) + 8 held-out regression runs (2 seeds x 4 cause types at mild + severe)
    run_specs: List[Tuple[str, str, PerturbationType, float, bool, str, str, str, str, int, str]] = [
        ("baseline", "Base", PerturbationType.NONE, 0.0, False, "gpt-4o-mini", "prompt_v1", "tools_v1", "corpus_v1", 101, "dev"),
    ]
    for n_idx in range(1, 11):
        sev = round(0.05 + (n_idx % 4) * 0.05, 2)
        run_specs.append((
            f"null_noise_{n_idx:02d}",
            f"Null-{n_idx:02d}",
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

    held_out_seeds = [303, 404]
    pert_defs = [
        (PerturbationType.PROMPT_CHANGE, "Prmpt", "gpt-4o-mini", "prompt_v2", "tools_v1", "corpus_v1"),
        (PerturbationType.MODEL_SWAP, "Model", "gpt-3.5-turbo-instruct", "prompt_v1", "tools_v1", "corpus_v1"),
        (PerturbationType.TOOL_SCHEMA_CHANGE, "Tool", "gpt-4o-mini", "prompt_v1", "tools_v2", "corpus_v1"),
        (PerturbationType.RETRIEVAL_CORPUS_CHANGE, "Retr", "gpt-4o-mini", "prompt_v1", "tools_v1", "corpus_v2"),
    ]
    for seed_idx, h_seed in enumerate(held_out_seeds):
        mag_label, sev = ("mild", 0.35) if seed_idx == 0 else ("severe", 0.85)
        for p_kind, short_p, m_name, p_hash, t_hash, r_ver in pert_defs:
            run_specs.append((
                f"{p_kind.value}_{mag_label}_s{h_seed}",
                f"{short_p}-{mag_label[0].upper()}",
                p_kind,
                sev,
                True,
                m_name,
                p_hash,
                t_hash if p_kind != PerturbationType.TOOL_SCHEMA_CHANGE else f"{t_hash}_{mag_label}",
                r_ver if p_kind != PerturbationType.RETRIEVAL_CORPUS_CHANGE else f"{r_ver}_{mag_label}",
                h_seed,
                "held_out",
            ))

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

            ds = (await client.post("/api/v1/datasets", json={"project_id": project_id, "name": "bench-golden-20"})).raise_for_status().json()
            ds_ver = (await client.post(f"/api/v1/datasets/{ds['id']}/versions", json={"version": 1, "cases": cases})).raise_for_status().json()
            dataset_version_id = ds_ver["id"]

            evaluators = (await client.get(f"/api/v1/evaluators?project_id={project_id}")).raise_for_status().json()["evaluators"]
            traj_ev = next(e for e in evaluators if e["name"] == "Trajectory Matcher")
            tool_ev = next(e for e in evaluators if e["name"] == "Tool Correctness")
            eval_configs = [
                {"evaluator_version_id": traj_ev["versions"][0]["id"], "code_ref": "trajectory_match", "weight": 0.6, "config": {"mode": "EXACT"}},
                {"evaluator_version_id": tool_ev["versions"][0]["id"], "code_ref": "tool_correctness", "weight": 0.4},
            ]

            for idx, (run_name, short_label, p_kind, severity, expect_reg, model_name, p_hash, t_hash, r_ver, seed, split) in enumerate(run_specs):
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
                    otlp_payload = _otel_to_otlp_payload(
                        raw_spans, str(project_id), str(av_id), exec_res["session_id"], case["case_key"]
                    )
                    t0 = time.perf_counter()
                    otlp_res = await otlp_client.post(otlp_endpoint, json=otlp_payload)
                    otlp_res.raise_for_status()
                    total_ingest_sec += time.perf_counter() - t0
                    total_traces += 1
                    total_spans += len(raw_spans)
                    trace_expectations.append((exec_res["trace_id"], [s.get("tool") for s in (exec_res.get("tool_outputs") or [])]))

                # Wait briefly for collector batch + worker flush
                for trace_id_chk, exp_tools in trace_expectations:
                    trace_data = None
                    for _ in range(30):
                        tr_resp = await client.get(f"/api/v1/traces/{trace_id_chk}")
                        if tr_resp.status_code == 200:
                            trace_data = tr_resp.json()
                            if len(trace_data.get("spans", [])) >= len(exp_tools):
                                break
                        await asyncio.sleep(0.25)
                    if trace_data:
                        traj = reconstruct_trajectory(trace_data["spans"])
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
                    await asyncio.sleep(0.25)
                detect_latency_ms = (time.perf_counter() - t_eval_start) * 1000.0
                if idx == 0:
                    baseline_run_id = run["id"]

                rep_resp = await client.get(f"/api/v1/reports/{run['id']}")
                report = rep_resp.json() if rep_resp.status_code == 200 else {}
                rca_cause = (report or {}).get("summary", {}).get("rca", {}).get("primary_cause", "UNKNOWN")
                run_records.append({
                    "run_id": str(run["id"]),
                    "agent_version_id": str(av_id),
                    "name": run_name,
                    "short_label": short_label,
                    "kind": p_kind,
                    "severity": severity,
                    "seed": seed,
                    "split": split,
                    "expect_reg": expect_reg,
                    "overall_score": float(run["overall_score"] or 0.0),
                    "is_regression": bool(run["is_regression"]),
                    "detect_latency_ms": detect_latency_ms,
                    "rca_cause": rca_cause,
                    "expected_cause": _expected_rca_cause(p_kind),
                })

            # Rerun determinism check on baseline and severe prompt run
            severe_prompt_idx = next(i for i, r in enumerate(run_records) if r["kind"] == PerturbationType.PROMPT_CHANGE and r["severity"] >= 0.8)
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
                    await asyncio.sleep(0.25)
                rerun_results = (await client.get(f"/api/v1/runs/{rerun['id']}/sessions")).raise_for_status().json()["sessions"]
                rerun_scores = sorted((str(r["case_key"]), float(r["score"])) for r in rerun_results if r.get("score") is not None)
                if orig_scores != rerun_scores or abs(float(rerun["overall_score"] or 0.0) - target["overall_score"]) > 1e-6:
                    det_check_ok = False

            endpoints = [
                ("GET /traces", f"/api/v1/traces?project_id={project_id}"),
                ("GET /sessions", f"/api/v1/sessions?project_id={project_id}"),
                ("GET /evaluation-runs", f"/api/v1/evaluation-runs?project_id={project_id}"),
                ("GET /regressions", f"/api/v1/regressions?project_id={project_id}"),
                ("GET /score-history", f"/api/v1/score-history?project_id={project_id}"),
            ]
            for label, url in endpoints:
                t0 = time.perf_counter()
                resp = await client.get(url)
                resp.raise_for_status()
                query_latencies[label] = (time.perf_counter() - t0) * 1000.0

            t0 = time.perf_counter()
            comp = await client.post("/api/v1/comparisons", json={
                "baseline_run_id": run_records[0]["run_id"],
                "candidate_run_id": run_records[severe_prompt_idx]["run_id"],
            })
            comp.raise_for_status()
            query_latencies["POST /comparisons"] = (time.perf_counter() - t0) * 1000.0
    else:
        from api.config import settings
        from api.main import app
        from api.services.dataset_service import dataset_service
        from api.services.evaluation_service import evaluation_service
        from api.services.project_service import project_service
        from api.services.regression_service import regression_service
        from api.services.trace_service import trace_service
        from httpx import ASGITransport, AsyncClient

        proj = await project_service.create_project("Traject Benchmark", f"bench-{uuid4().hex[:8]}")
        project_id = proj["id"]
        await evaluation_service.ensure_builtin_evaluators(project_id)

        agent = await project_service.create_agent(project_id, "reference-bench-agent")
        agent_id = agent["id"]
        ds = await dataset_service.create_dataset(project_id, "bench-golden-20")
        ds_ver = await dataset_service.create_dataset_version(ds["id"], version=1, cases=cases)
        dataset_version_id = ds_ver["id"]

        evaluators = await evaluation_service.list_evaluators(project_id)
        traj_ev = next(e for e in evaluators if e["name"] == "Trajectory Matcher")
        tool_ev = next(e for e in evaluators if e["name"] == "Tool Correctness")
        eval_configs = [
            {"evaluator_version_id": traj_ev["versions"][0]["id"], "code_ref": "trajectory_match", "weight": 0.6, "config": {"mode": "EXACT"}},
            {"evaluator_version_id": tool_ev["versions"][0]["id"], "code_ref": "tool_correctness", "weight": 0.4},
        ]

        for idx, (run_name, short_label, p_kind, severity, expect_reg, model_name, p_hash, t_hash, r_ver, seed, split) in enumerate(run_specs):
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
                otlp_payload = _otel_to_otlp_payload(
                    raw_spans, str(project_id), str(av_id), exec_res["session_id"], case["case_key"]
                )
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
            rca_cause = (report or {}).get("summary", {}).get("rca", {}).get("primary_cause", "UNKNOWN")
            run_records.append({
                "run_id": str(run["id"]),
                "agent_version_id": str(av_id),
                "name": run_name,
                "short_label": short_label,
                "kind": p_kind,
                "severity": severity,
                "seed": seed,
                "split": split,
                "expect_reg": expect_reg,
                "overall_score": float(run["overall_score"]),
                "is_regression": bool(run["is_regression"]),
                "detect_latency_ms": detect_latency_ms,
                "rca_cause": rca_cause,
                "expected_cause": _expected_rca_cause(p_kind),
            })

        severe_prompt_idx = next(i for i, r in enumerate(run_records) if r["kind"] == PerturbationType.PROMPT_CHANGE and r["severity"] >= 0.8)
        for target in (run_records[0], run_records[severe_prompt_idx]):
            orig_results = await evaluation_service.get_run_results(target["run_id"])
            orig_scores = sorted((str(r["case_key"]), float(r["score"])) for r in orig_results if r["score"] is not None)
            rerun = await evaluation_service.trigger_evaluation_run(
                project_id=project_id,
                dataset_version_id=dataset_version_id,
                agent_version_id=(await evaluation_service.get_run(target["run_id"]))["agent_version_id"],
                evaluator_configs=eval_configs,
                name=f"{target['name']}_determinism_check",
                baseline_run_id=baseline_run_id,
            )
            rerun_results = await evaluation_service.get_run_results(str(rerun["id"]))
            rerun_scores = sorted((str(r["case_key"]), float(r["score"])) for r in rerun_results if r["score"] is not None)
            if orig_scores != rerun_scores or float(rerun["overall_score"]) != target["overall_score"]:
                det_check_ok = False

        settings.AUTH_ENABLED = False
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            endpoints = [
                ("GET /traces", f"/api/v1/traces?project_id={project_id}"),
                ("GET /sessions", f"/api/v1/sessions?project_id={project_id}"),
                ("GET /evaluation-runs", f"/api/v1/evaluation-runs?project_id={project_id}"),
                ("GET /regressions", f"/api/v1/regressions?project_id={project_id}"),
                ("GET /score-history", f"/api/v1/score-history?project_id={project_id}"),
            ]
            for label, url in endpoints:
                t0 = time.perf_counter()
                resp = await client.get(url)
                resp.raise_for_status()
                query_latencies[label] = (time.perf_counter() - t0) * 1000.0

            t0 = time.perf_counter()
            comp = await client.post("/api/v1/comparisons", json={
                "baseline_run_id": run_records[0]["run_id"],
                "candidate_run_id": run_records[severe_prompt_idx]["run_id"],
            })
            comp.raise_for_status()
            query_latencies["POST /comparisons"] = (time.perf_counter() - t0) * 1000.0

    # Aggregate benchmark KPIs
    null_runs = [r for r in run_records if not r["expect_reg"] and r["kind"] == PerturbationType.NOISE]
    false_positives = sum(1 for r in null_runs if r["is_regression"])
    fp_rate = false_positives / max(len(null_runs), 1)
    fp_ci = _wilson_ci(false_positives, len(null_runs))

    reg_runs = [r for r in run_records if r["expect_reg"]]
    detected = sum(1 for r in reg_runs if r["is_regression"])
    detection_rate = detected / max(len(reg_runs), 1)
    det_ci = _wilson_ci(detected, len(reg_runs))

    held_out_detected = [r for r in reg_runs if r["split"] == "held_out" and r["is_regression"]]
    rca_correct = sum(1 for r in held_out_detected if r["rca_cause"] == r["expected_cause"])
    rca_accuracy = rca_correct / max(len(held_out_detected), 1)

    # Build 4x4 confusion matrix on held-out detected regressions
    confusion: Dict[str, Dict[str, int]] = {c: {c2: 0 for c2 in CAUSE_CLASSES} for c in CAUSE_CLASSES}
    for r in held_out_detected:
        exp = r["expected_cause"]
        obs = r["rca_cause"] if r["rca_cause"] in CAUSE_CLASSES else CAUSE_CLASSES[0]
        if exp in confusion:
            confusion[exp][obs] = confusion[exp].get(obs, 0) + 1

    recon_acc = recon_matches / max(total_traces, 1)
    traces_per_sec = total_traces / max(total_ingest_sec, 1e-6)
    spans_per_sec = total_spans / max(total_ingest_sec, 1e-6)
    median_detect_ms = statistics.median(r["detect_latency_ms"] for r in reg_runs)

    # Charts
    base_scores = [r["overall_score"] for r in run_records if not r["expect_reg"]]
    mean_b = sum(base_scores) / len(base_scores)
    std_b = statistics.stdev(base_scores) if len(base_scores) > 1 else 0.0
    lcl_b = max(0.0, mean_b - 3.0 * std_b)
    _write_score_chart_svg(run_records, lcl_b, mean_b, CHARTS_DIR / "benchmark_scores.svg")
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
        "## 1. Corpus & Experimental Setup",
        "",
        f"- **Execution Mode:** {mode_desc}",
        "- **Corpus Origin:** Synthetic traces generated by the seeded reference agent (`packages/reference-agent`). Real production agent traffic may differ in variance and failure modes.",
        f"- **Dataset Cases:** {len(cases)} golden cases (`bench_case_01` through `bench_case_20`)",
        f"- **Total Traces Ingested:** {total_traces} traces ({total_spans} OTLP spans)",
        f"- **Null Runs:** {len(null_runs)} noise-perturbed runs (`severity=0.05..0.20`, seeds `201..210`)",
        f"- **Held-Out Perturbed Regression Runs:** {len(reg_runs)} runs across 4 perturbation types (`prompt_change`, `model_swap`, `tool_schema_change`, `retrieval_corpus_change`) at mild (`0.35`, seed `303`) and severe (`0.85`, seed `404`) magnitudes",
        "",
        "## 2. Headline Metrics",
        "",
        "| Metric | Result | 95% Wilson CI |",
        "| :--- | :--- | :--- |",
        f"| **Trajectory Reconstruction Accuracy** | **{recon_acc * 100:.1f}%** ({recon_matches}/{total_traces} traces) | - |",
        f"| **Regression Detection Rate** | **{detection_rate * 100:.1f}%** ({detected}/{len(reg_runs)} perturbed runs) | [{det_ci[0] * 100:.1f}%, {det_ci[1] * 100:.1f}%] |",
        f"| **False-Positive Rate (Null Runs)** | **{fp_rate * 100:.1f}%** ({false_positives}/{len(null_runs)} null runs) | [{fp_ci[0] * 100:.1f}%, {fp_ci[1] * 100:.1f}%] |",
        f"| **Held-Out RCA Attribution Accuracy** | **{rca_accuracy * 100:.1f}%** ({rca_correct}/{max(len(held_out_detected), 1)} detected regressions) | - |",
        f"| **Median Detection Latency** | **{median_detect_ms:.2f} ms** | - |",
        f"| **Ingestion Throughput** | **{traces_per_sec:.1f} traces/s** ({spans_per_sec:.1f} spans/s) | - |",
        f"| **Deterministic Rerun Check** | **{'IDENTICAL (PASS)' if det_check_ok else 'DRIFT DETECTED (FAIL)'}** | - |",
        "",
        "## 3. Detection Rate Breakdown by Regression Type & Magnitude",
        "",
        "| Regression Type | Mild (0.35) | Severe (0.85) | Overall |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for p_kind, *_ in pert_defs:
        mild_r = [r for r in reg_runs if r["kind"] == p_kind and r["severity"] < 0.5]
        sev_r = [r for r in reg_runs if r["kind"] == p_kind and r["severity"] >= 0.5]
        all_r = mild_r + sev_r
        m_ok = sum(1 for r in mild_r if r["is_regression"])
        s_ok = sum(1 for r in sev_r if r["is_regression"])
        a_ok = m_ok + s_ok
        lines.append(
            f"| `{p_kind.value}` | {m_ok}/{len(mild_r)} ({(m_ok / max(len(mild_r), 1)) * 100:.0f}%) | "
            f"{s_ok}/{len(sev_r)} ({(s_ok / max(len(sev_r), 1)) * 100:.0f}%) | "
            f"{a_ok}/{len(all_r)} ({(a_ok / max(len(all_r), 1)) * 100:.0f}%) |"
        )

    lines.extend([
        "",
        "## 4. Held-Out RCA Per-Class Accuracy & Confusion Matrix",
        "",
        "| Expected \\ Observed | PROMPT_DRIFT | MODEL_DRIFT | TOOL_INTERFACE_SHIFT | RETRIEVAL_DRIFT | Per-Class Accuracy |",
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
        "## 5. Run-Level Results",
        "",
        "| Run | Seed | Perturbation | Severity | Composite Score | Detected | Expected RCA | Observed RCA | Latency (ms) |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ])
    for r in run_records:
        lines.append(
            f"| `{r['name']}` | {r['seed']} | `{r['kind'].value}` | {r['severity']:.2f} | "
            f"`{r['overall_score']:.4f}` | {'YES' if r['is_regression'] else 'NO'} | "
            f"`{r['expected_cause']}` | `{r['rca_cause']}` | {r['detect_latency_ms']:.2f} |"
        )

    lines.extend([
        "",
        "## 6. Dashboard Query Latency",
        "",
        "| Endpoint | Latency (ms) |",
        "| :--- | :--- |",
    ])
    for label, ms in query_latencies.items():
        lines.append(f"| `{label}` | {ms:.2f} |")

    lines.extend([
        "",
        "## 7. Charts",
        "",
        "### Composite Score Across Runs (with Baseline Mean & LCL)",
        "",
        "![Benchmark Scores](charts/benchmark_scores.svg)",
        "",
        "### Dashboard Query Latency",
        "",
        "![Dashboard Query Latency](charts/benchmark_latency.svg)",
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

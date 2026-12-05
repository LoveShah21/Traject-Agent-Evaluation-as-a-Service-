import asyncio
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Dict, List
from uuid import uuid4

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from api.main import app
from api.services.dataset_service import dataset_service
from api.services.evaluation_service import evaluation_service
from api.services.project_service import project_service
from api.services.regression_service import regression_service
from api.services.trace_service import trace_service
from httpx import ASGITransport, AsyncClient
from reference_agent.perturbations import PerturbationConfig, PerturbationType
from reference_agent.runner import AgentRunner
from reference_agent.tracer import get_in_memory_exporter, setup_telemetry
from traject_schemas.events import EventType
from traject_trajectory.reconstruction import reconstruct_trajectory

ROOT_DIR = Path(__file__).resolve().parents[1]
REPORT_PATH = ROOT_DIR / "docs" / "BENCHMARK_REPORT.md"
CHARTS_DIR = ROOT_DIR / "docs" / "charts"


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
    width, height = 840, 280
    pad_l, pad_r, pad_t, pad_b = 56, 30, 32, 68
    inner_w = width - pad_l - pad_r
    inner_h = height - pad_t - pad_b

    def x_at(idx: int) -> float:
        return pad_l + (idx / max(len(run_records) - 1, 1)) * inner_w

    def y_at(score: float) -> float:
        return pad_t + (1.0 - max(0.0, min(1.0, score))) * inner_h

    poly = " ".join(f"{x_at(i):.1f},{y_at(r['overall_score']):.1f}" for i, r in enumerate(run_records))
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#0f172a" rx="10"/>',
        '<text x="20" y="20" fill="#f8fafc" font-family="monospace" font-size="13" font-weight="bold">Traject Benchmark: Composite Score Across Baseline, Null, and Perturbed Runs</text>',
    ]
    for t in [0.0, 0.25, 0.5, 0.75, 1.0]:
        y = y_at(t)
        lines.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" stroke="#1e293b" stroke-width="1"/>')
        lines.append(f'<text x="{pad_l - 8}" y="{y + 4:.1f}" text-anchor="end" fill="#94a3b8" font-family="monospace" font-size="10">{t:.2f}</text>')

    lines.append(f'<line x1="{pad_l}" y1="{y_at(mean):.1f}" x2="{width - pad_r}" y2="{y_at(mean):.1f}" stroke="#6366f1" stroke-width="1.5"/>')
    lines.append(f'<line x1="{pad_l}" y1="{y_at(lcl):.1f}" x2="{width - pad_r}" y2="{y_at(lcl):.1f}" stroke="#f43f5e" stroke-dasharray="5,4" stroke-width="1.5"/>')
    lines.append(f'<polyline fill="none" stroke="#818cf8" stroke-width="2.2" points="{poly}"/>')

    for i, r in enumerate(run_records):
        cx, cy = x_at(i), y_at(r["overall_score"])
        color = "#f43f5e" if r["is_regression"] else "#10b981"
        lines.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="5" fill="{color}" stroke="#ffffff" stroke-width="1.5"/>')
        lines.append(f'<text x="{cx:.1f}" y="{height - 38}" text-anchor="middle" fill="#cbd5e1" font-family="monospace" font-size="9">{r["short_label"]}</text>')
        lines.append(f'<text x="{cx:.1f}" y="{height - 24}" text-anchor="middle" fill="#94a3b8" font-family="monospace" font-size="9">{r["overall_score"]:.2f}</text>')

    lines.append("</svg>")
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_latency_chart_svg(latencies: Dict[str, float], path: Path) -> None:
    width, height = 720, 240
    pad_l, pad_r, pad_t = 180, 50, 36
    bar_h = 20
    gap = 12
    max_val = max(max(latencies.values()), 1.0)
    inner_w = width - pad_l - pad_r

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#0f172a" rx="10"/>',
        '<text x="20" y="22" fill="#f8fafc" font-family="monospace" font-size="13" font-weight="bold">Dashboard Query Latency (ms)</text>',
    ]
    for idx, (label, ms) in enumerate(latencies.items()):
        y = pad_t + idx * (bar_h + gap)
        bw = max(4.0, (ms / max_val) * inner_w)
        lines.append(f'<text x="{pad_l - 10}" y="{y + 14}" text-anchor="end" fill="#cbd5e1" font-family="monospace" font-size="11">{label}</text>')
        lines.append(f'<rect x="{pad_l}" y="{y}" width="{bw:.1f}" height="{bar_h}" fill="#6366f1" rx="4"/>')
        lines.append(f'<text x="{pad_l + bw + 8:.1f}" y="{y + 14}" fill="#e2e8f0" font-family="monospace" font-size="11">{ms:.2f} ms</text>')
    lines.append("</svg>")
    path.write_text("\n".join(lines), encoding="utf-8")


async def run_benchmark() -> None:
    CHARTS_DIR.mkdir(parents=True, exist_ok=True)
    setup_telemetry(use_in_memory=True)
    exporter = get_in_memory_exporter()
    runner = AgentRunner()

    proj = await project_service.create_project("Benchmark Project", f"bench-{uuid4().hex[:6]}")
    project_id = proj["id"]
    agent = await project_service.create_agent(proj["id"] if isinstance(proj["id"], type(uuid4())) else uuid4(), "bench-agent")
    agent_id = agent["id"]

    cases = _build_cases(20)
    ds = await dataset_service.create_dataset(project_id, "Benchmark 20-Case Suite")
    ds_ver = await dataset_service.create_dataset_version(ds["id"], version=1, cases=cases)
    dataset_version_id = ds_ver["id"]

    evaluators = await evaluation_service.list_evaluators(project_id)
    traj_ev = next(e for e in evaluators if e["name"] == "Trajectory Matcher")
    tool_ev = next(e for e in evaluators if e["name"] == "Tool Correctness")
    eval_configs = [
        {"evaluator_version_id": traj_ev["versions"][0]["id"], "code_ref": "trajectory_match", "weight": 0.6, "config": {"mode": "EXACT"}},
        {"evaluator_version_id": tool_ev["versions"][0]["id"], "code_ref": "tool_correctness", "weight": 0.4},
    ]

    run_specs = [
        ("baseline", "Base", PerturbationType.NONE, 0.0, False, "gpt-4o-mini", "prompt_v1"),
        ("null_noise_1", "Null-1", PerturbationType.NOISE, 0.2, False, "gpt-4o-mini", "prompt_v1"),
        ("null_noise_2", "Null-2", PerturbationType.NOISE, 0.3, False, "gpt-4o-mini", "prompt_v1"),
        ("null_noise_3", "Null-3", PerturbationType.NOISE, 0.4, False, "gpt-4o-mini", "prompt_v1"),
        ("prompt_mild", "Prmpt-M", PerturbationType.PROMPT_CHANGE, 0.35, True, "gpt-4o-mini", "prompt_v2_mild"),
        ("prompt_severe", "Prmpt-S", PerturbationType.PROMPT_CHANGE, 0.85, True, "gpt-4o-mini", "prompt_v2_sev"),
        ("model_mild", "Model-M", PerturbationType.MODEL_SWAP, 0.35, True, "gpt-3.5-turbo-instruct", "prompt_v1"),
        ("model_severe", "Model-S", PerturbationType.MODEL_SWAP, 0.85, True, "gpt-3.5-turbo-instruct", "prompt_v1"),
        ("tool_mild", "Tool-M", PerturbationType.TOOL_SCHEMA_CHANGE, 0.35, True, "gpt-4o-mini", "prompt_v1"),
        ("tool_severe", "Tool-S", PerturbationType.TOOL_SCHEMA_CHANGE, 0.85, True, "gpt-4o-mini", "prompt_v1"),
        ("retr_mild", "Retr-M", PerturbationType.RETRIEVAL_CORPUS_CHANGE, 0.35, True, "gpt-4o-mini", "prompt_v1"),
        ("retr_severe", "Retr-S", PerturbationType.RETRIEVAL_CORPUS_CHANGE, 0.85, True, "gpt-4o-mini", "prompt_v1"),
    ]

    total_traces = 0
    total_spans = 0
    total_ingest_sec = 0.0
    recon_matches = 0
    run_records: List[Dict[str, Any]] = []
    baseline_run_id = None

    for idx, (run_name, short_label, p_kind, severity, expect_reg, model_name, p_hash) in enumerate(run_specs):
        av = await project_service.create_agent_version(
            agent_id=agent_id,
            version=f"v1.{idx}.0",
            model_provider="openai",
            model_name=model_name,
            prompt_hash=p_hash,
        )
        av_id = av["id"]
        pert_cfg = PerturbationConfig(kind=p_kind, severity=severity, seed=42 + idx)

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

            # Reconstruction accuracy check against emitted spans
            trace_data = await trace_service.get_trace(exec_res["trace_id"])
            traj = reconstruct_trajectory(trace_data["spans"])
            observed_tools = [e.tool_name for e in traj.events if e.event_type == EventType.TOOL_CALL]
            expected_tools = [s.get("tool") for s in (
                exec_res.get("tool_outputs") or []
            )]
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
            "name": run_name,
            "short_label": short_label,
            "kind": p_kind,
            "severity": severity,
            "expect_reg": expect_reg,
            "overall_score": float(run["overall_score"]),
            "is_regression": bool(run["is_regression"]),
            "detect_latency_ms": detect_latency_ms,
            "rca_cause": rca_cause,
            "expected_cause": _expected_rca_cause(p_kind),
        })

    # Rerun determinism check on baseline and severe prompt run
    det_check_ok = True
    for target in (run_records[0], run_records[5]):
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

    # Measure dashboard query latencies via FastAPI ASGI
    from api.config import settings
    settings.AUTH_ENABLED = False
    query_latencies: Dict[str, float] = {}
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
            "candidate_run_id": run_records[5]["run_id"],
        })
        comp.raise_for_status()
        query_latencies["POST /comparisons"] = (time.perf_counter() - t0) * 1000.0

    # Aggregate benchmark KPIs
    null_runs = [r for r in run_records if not r["expect_reg"] and r["kind"] == PerturbationType.NOISE]
    false_positives = sum(1 for r in null_runs if r["is_regression"])
    fp_rate = false_positives / max(len(null_runs), 1)

    reg_runs = [r for r in run_records if r["expect_reg"]]
    detected = sum(1 for r in reg_runs if r["is_regression"])
    detection_rate = detected / max(len(reg_runs), 1)

    rca_correct = sum(
        1 for r in reg_runs if r["is_regression"] and r["rca_cause"] == r["expected_cause"]
    )
    rca_accuracy = rca_correct / max(detected, 1)

    recon_acc = recon_matches / max(total_traces, 1)
    traces_per_sec = total_traces / max(total_ingest_sec, 1e-6)
    spans_per_sec = total_spans / max(total_ingest_sec, 1e-6)
    median_detect_ms = statistics.median(r["detect_latency_ms"] for r in reg_runs)

    # Charts
    base_scores = [r["overall_score"] for r in run_records[:4]]
    mean_b = sum(base_scores) / len(base_scores)
    std_b = statistics.stdev(base_scores) if len(base_scores) > 1 else 0.0
    lcl_b = max(0.0, mean_b - 3.0 * std_b)
    _write_score_chart_svg(run_records, lcl_b, mean_b, CHARTS_DIR / "benchmark_scores.svg")
    _write_latency_chart_svg(query_latencies, CHARTS_DIR / "benchmark_latency.svg")

    lines = [
        "# Traject Benchmark Report",
        "",
        "Generated automatically by `make benchmark` (`benchmarks/run_benchmark.py`).",
        "",
        "## 1. Corpus & Experimental Setup",
        "",
        f"- **Dataset Cases:** {len(cases)} golden cases (`bench_case_01` through `bench_case_20`)",
        f"- **Total Traces Ingested:** {total_traces} traces ({total_spans} OTLP spans)",
        "- **Null Runs:** 3 noise-perturbed runs (`severity=0.2, 0.3, 0.4`)",
        "- **Perturbed Regression Runs:** 8 runs across 4 perturbation types (`prompt_change`, `model_swap`, `tool_schema_change`, `retrieval_corpus_change`) at mild (`0.35`) and severe (`0.85`) magnitudes",
        "",
        "## 2. Headline Metrics",
        "",
        "| Metric | Result |",
        "| :--- | :--- |",
        f"| **Trajectory Reconstruction Accuracy** | **{recon_acc * 100:.1f}%** ({recon_matches}/{total_traces} traces) |",
        f"| **Regression Detection Rate** | **{detection_rate * 100:.1f}%** ({detected}/{len(reg_runs)} perturbed runs) |",
        f"| **False-Positive Rate (Null Runs)** | **{fp_rate * 100:.1f}%** ({false_positives}/{len(null_runs)} null runs) |",
        f"| **RCA Attribution Accuracy** | **{rca_accuracy * 100:.1f}%** ({rca_correct}/{max(detected, 1)} detected regressions) |",
        f"| **Median Detection Latency** | **{median_detect_ms:.2f} ms** |",
        f"| **Ingestion Throughput** | **{traces_per_sec:.1f} traces/s** ({spans_per_sec:.1f} spans/s) |",
        f"| **Deterministic Rerun Check** | **{'IDENTICAL (PASS)' if det_check_ok else 'DRIFT DETECTED (FAIL)'}** |",
        "",
        "## 3. Detection Rate & RCA Attribution by Perturbation Type and Magnitude",
        "",
        "| Run | Perturbation | Severity | Composite Score | Detected | Expected RCA | Observed RCA | Latency (ms) |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in run_records:
        lines.append(
            f"| `{r['name']}` | `{r['kind'].value}` | {r['severity']:.2f} | "
            f"`{r['overall_score']:.4f}` | {'YES' if r['is_regression'] else 'NO'} | "
            f"`{r['expected_cause']}` | `{r['rca_cause']}` | {r['detect_latency_ms']:.2f} |"
        )

    lines.extend([
        "",
        "## 4. Dashboard Query Latency",
        "",
        "| Endpoint | Latency (ms) |",
        "| :--- | :--- |",
    ])
    for label, ms in query_latencies.items():
        lines.append(f"| `{label}` | {ms:.2f} |")

    lines.extend([
        "",
        "## 5. Charts",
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
    print(f"Benchmark complete. Wrote {REPORT_PATH} ({total_traces} traces, {total_spans} spans).")


if __name__ == "__main__":
    asyncio.run(run_benchmark())

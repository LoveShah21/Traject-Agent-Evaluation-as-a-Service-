"""Faculty presentation live demo script for Traject.

Runs against the live Docker Compose stack using a dedicated demo project:
1. Creates a demo project, agent, and baseline/candidate agent versions.
2. Creates a 5-case golden dataset version.
3. Emits reference-agent OTLP traces for 3 healthy baseline runs and 1 severe prompt-change run.
4. Triggers 3 BASELINE evaluation runs and 1 CANDIDATE evaluation run.
5. Prints real timings, session trajectory, evidence, regression alert, and report summary.
"""
import asyncio
import json
import os
import sys
import time
from typing import Any, Dict, List
from uuid import uuid4

import httpx
from reference_agent.perturbations import PerturbationConfig, PerturbationType
from reference_agent.runner import AgentRunner
from reference_agent.tracer import get_in_memory_exporter, setup_telemetry

API_BASE = os.environ.get("TRAJECT_API_URL", "http://localhost:8000").rstrip("/")
OTLP_ENDPOINT = os.environ.get("TRAJECT_OTLP_ENDPOINT", "http://localhost:4318/v1/traces")
API_KEY = os.environ.get("TRAJECT_API_KEY", "traject_dev_engineer_key")

DEMO_CASES: List[Dict[str, Any]] = [
    {
        "case_key": "demo_case_01",
        "input": "Find flight from Paris to Tokyo and calculate total cost with 2 excess bags.",
        "expected_output": "$950",
        "expected_trajectory": [{"tool": "web_search"}, {"tool": "retrieval"}, {"tool": "calculator"}],
        "plan": [
            {"tool": "web_search", "args": {"query": "flight Paris Tokyo airline"}},
            {"tool": "retrieval", "args": {"query": "excess baggage fee", "collection": "flight_policies"}},
            {"tool": "calculator", "args": {"expression": "850 + (2 * 50)"}},
        ],
    },
    {
        "case_key": "demo_case_02",
        "input": "Check hotel price in Tokyo for 4 nights at $180/night plus $45 tax.",
        "expected_output": "$765",
        "expected_trajectory": [{"tool": "web_search"}, {"tool": "retrieval"}, {"tool": "calculator"}],
        "plan": [
            {"tool": "web_search", "args": {"query": "Tokyo hotel rate"}},
            {"tool": "retrieval", "args": {"query": "hotel tax policy", "collection": "travel_policies"}},
            {"tool": "calculator", "args": {"expression": "4 * 180 + 45"}},
        ],
    },
    {
        "case_key": "demo_case_03",
        "input": "Calculate JR Pass cost for 2 adults at $320 each with 10% group discount.",
        "expected_output": "$576",
        "expected_trajectory": [{"tool": "web_search"}, {"tool": "retrieval"}, {"tool": "calculator"}],
        "plan": [
            {"tool": "web_search", "args": {"query": "JR Pass 7 day price"}},
            {"tool": "retrieval", "args": {"query": "rail pass group discount", "collection": "rail_policies"}},
            {"tool": "calculator", "args": {"expression": "2 * 320 * 0.9"}},
        ],
    },
    {
        "case_key": "demo_case_04",
        "input": "Compute airport transfer for 3 passengers at $35 per person plus $15 luggage fee.",
        "expected_output": "$120",
        "expected_trajectory": [{"tool": "web_search"}, {"tool": "retrieval"}, {"tool": "calculator"}],
        "plan": [
            {"tool": "web_search", "args": {"query": "Narita airport shuttle fee"}},
            {"tool": "retrieval", "args": {"query": "luggage surcharge rules", "collection": "transfer_policies"}},
            {"tool": "calculator", "args": {"expression": "3 * 35 + 15"}},
        ],
    },
    {
        "case_key": "demo_case_05",
        "input": "Estimate travel insurance for 10 days at $12/day plus $20 medical rider.",
        "expected_output": "$140",
        "expected_trajectory": [{"tool": "web_search"}, {"tool": "retrieval"}, {"tool": "calculator"}],
        "plan": [
            {"tool": "web_search", "args": {"query": "international travel insurance daily rate"}},
            {"tool": "retrieval", "args": {"query": "medical rider coverage", "collection": "insurance_policies"}},
            {"tool": "calculator", "args": {"expression": "10 * 12 + 20"}},
        ],
    },
]


def _to_otlp_spans(raw_spans: list, project_id: str, agent_version_id: str, session_id: str, case_key: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for sp in raw_spans:
        attrs = [{"key": k, "value": {"stringValue": str(v)}} for k, v in sp.attributes.items()]
        attrs.extend([
            {"key": "traject.project_id", "value": {"stringValue": project_id}},
            {"key": "traject.agent_version_id", "value": {"stringValue": agent_version_id}},
            {"key": "traject.session_id", "value": {"stringValue": session_id}},
            {"key": "traject.case_id", "value": {"stringValue": case_key}},
        ])
        out.append({
            "traceId": format(sp.context.trace_id, "032x"),
            "spanId": format(sp.context.span_id, "016x"),
            "parentSpanId": format(sp.parent.span_id, "016x") if sp.parent else "",
            "name": sp.name,
            "kind": int(sp.kind.value),
            "startTimeUnixNano": str(sp.start_time),
            "endTimeUnixNano": str(sp.end_time),
            "attributes": attrs,
            "status": {"code": int(sp.status.status_code.value), "message": sp.status.description or ""},
        })
    return out


async def main() -> None:
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    t_total_start = time.perf_counter()
    setup_telemetry(use_in_memory=True)
    exporter = get_in_memory_exporter()
    runner = AgentRunner()

    headers = {"Authorization": f"Bearer {API_KEY}"}
    async with httpx.AsyncClient(base_url=API_BASE, headers=headers, timeout=30.0) as client, \
            httpx.AsyncClient(timeout=30.0) as otlp:

        # 1. Create dedicated demo project, agent, and dataset
        t0 = time.perf_counter()
        slug = f"faculty-demo-{uuid4().hex[:6]}"
        proj = (await client.post("/api/v1/projects", json={
            "name": f"Faculty Demo ({slug})",
            "slug": slug,
            "description": "Live faculty presentation demo project",
        })).raise_for_status().json()
        project_id = proj["id"]

        agent = (await client.post(f"/api/v1/projects/{project_id}/agents", json={
            "name": "travel-booking-agent",
            "description": "Reference multi-step travel agent",
        })).raise_for_status().json()
        agent_id = agent["id"]

        dataset_cases = [
            {k: v for k, v in c.items() if k != "plan"} for c in DEMO_CASES
        ]
        ds = (await client.post("/api/v1/datasets", json={
            "project_id": project_id,
            "name": "demo-booking-suite-5",
            "description": "5-case travel booking golden suite",
        })).raise_for_status().json()
        ds_ver = (await client.post(f"/api/v1/datasets/{ds['id']}/versions", json={
            "version": 1,
            "cases": dataset_cases,
        })).raise_for_status().json()
        dataset_version_id = ds_ver["id"]

        evaluators = (await client.get(f"/api/v1/evaluators?project_id={project_id}")).raise_for_status().json()["evaluators"]
        traj_ev = next(e for e in evaluators if e["name"] == "Trajectory Matcher")
        tool_ev = next(e for e in evaluators if e["name"] == "Tool Correctness")
        eval_configs = [
            {"evaluator_version_id": traj_ev["versions"][0]["id"], "code_ref": "trajectory_match", "weight": 0.6, "config": {"mode": "SEMANTIC"}},
            {"evaluator_version_id": tool_ev["versions"][0]["id"], "code_ref": "tool_correctness", "weight": 0.4},
        ]
        print(f"[1/5] Provisioned project={project_id} ({slug}) dataset_version={dataset_version_id} in {(time.perf_counter() - t0):.2f}s")

        # 2. Emit & evaluate 3 healthy baseline runs + 1 severe prompt_change run
        run_specs = [
            ("Baseline v1.0.1", "v1.0.1", "BASELINE", PerturbationType.NOISE, 0.25, 101, "prompt_v1_baseline"),
            ("Baseline v1.0.2", "v1.0.2", "BASELINE", PerturbationType.NOISE, 0.25, 102, "prompt_v1_baseline"),
            ("Baseline v1.0.3", "v1.0.3", "BASELINE", PerturbationType.NOISE, 0.25, 104, "prompt_v1_baseline"),
            ("Candidate v2.0.0 (Prompt Drift)", "v2.0.0", "CANDIDATE", PerturbationType.PROMPT_CHANGE, 0.95, 301, "prompt_v2_perturbed_95"),
        ]

        baseline_run_id = None
        last_run = None
        sample_session_id = None

        for idx, (run_name, ver_str, run_type, p_kind, sev, seed, p_hash) in enumerate(run_specs):
            av = (await client.post(f"/api/v1/agents/{agent_id}/versions", json={
                "version": ver_str,
                "model_provider": "openai",
                "model_name": "gpt-4o-mini",
                "prompt_hash": p_hash,
                "tool_schema_hash": "tools_v1",
                "retrieval_corpus_version": "corpus_v1",
            })).raise_for_status().json()
            av_id = av["id"]

            t_ing = time.perf_counter()
            batch_spans: List[Dict[str, Any]] = []
            trace_checks: List[tuple[str, int]] = []
            pert_cfg = PerturbationConfig(kind=p_kind, severity=sev, seed=seed)
            for c_idx, case in enumerate(DEMO_CASES):
                exporter.clear()
                res = runner.execute_session(
                    task_input=case["input"],
                    case_id=case["case_key"],
                    project_id=str(project_id),
                    agent_version_id=str(av_id),
                    plan_steps=case["plan"],
                    perturbation=pert_cfg,
                    case_index=c_idx,
                )
                raw = exporter.get_finished_spans()
                batch_spans.extend(_to_otlp_spans(raw, str(project_id), str(av_id), res["session_id"], case["case_key"]))
                trace_checks.append((res["trace_id"], len(raw)))
                if run_type == "CANDIDATE" and c_idx == 0:
                    sample_session_id = res["session_id"]

            (await otlp.post(OTLP_ENDPOINT, json={
                "resourceSpans": [{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "demo-agent"}}]}, "scopeSpans": [{"spans": batch_spans}]}]
            })).raise_for_status()

            pending = list(trace_checks)
            for _ in range(60):
                if not pending:
                    break
                resps = await asyncio.gather(*(client.get(f"/api/v1/traces/{tid}") for tid, _ in pending))
                pending = [
                    item for item, r in zip(pending, resps)
                    if not (r.status_code == 200 and len(r.json().get("spans", [])) >= item[1])
                ]
                if pending:
                    await asyncio.sleep(0.2)
            ingest_sec = time.perf_counter() - t_ing

            t_eval = time.perf_counter()
            trig = (await client.post("/api/v1/evaluation-runs", json={
                "project_id": project_id,
                "dataset_version_id": dataset_version_id,
                "agent_version_id": av_id,
                "name": run_name,
                "run_type": run_type,
                "baseline_run_id": None if run_type == "BASELINE" else baseline_run_id,
                "evaluators": eval_configs,
            })).raise_for_status().json()
            run = trig
            for _ in range(60):
                r_poll = (await client.get(f"/api/v1/evaluation-runs/{trig['id']}")).raise_for_status().json()
                if r_poll["status"] in ("COMPLETED", "FAILED"):
                    run = r_poll
                    break
                await asyncio.sleep(0.15)
            eval_sec = time.perf_counter() - t_eval
            if idx == 0:
                baseline_run_id = run["id"]
            last_run = run
            print(
                f"[{idx + 2}/5] {run_name}: status={run['status']} score={run['overall_score']} "
                f"is_regression={run['is_regression']} ingest={ingest_sec:.2f}s eval={eval_sec:.2f}s"
            )

        assert last_run is not None and sample_session_id is not None
        # 3. Inspect session, evidence, regression alert, and report
        sess_detail = (await client.get(f"/api/v1/sessions/{sample_session_id}")).raise_for_status().json()
        run_sessions = (await client.get(f"/api/v1/runs/{last_run['id']}/sessions")).raise_for_status().json()
        regressions = (await client.get(f"/api/v1/regressions?project_id={project_id}")).raise_for_status().json()
        report = (await client.get(f"/api/v1/reports/{last_run['id']}")).raise_for_status().json()

        print("\n=== DEMO SUMMARY ===")
        print(f"Project ID:         {project_id} ({slug})")
        print(f"Sample Session ID:  {sample_session_id} (trajectory events={len(sess_detail['trajectory']['events'])}, hash={sess_detail['trajectory']['trajectory_hash'][:16]}...)")
        print(f"Candidate Run ID:   {last_run['id']} (score={last_run['overall_score']}, is_regression={last_run['is_regression']})")
        print(f"Evaluated Cases:    {len(run_sessions.get('sessions', []))}")
        if regressions.get("regressions"):
            ev = regressions["regressions"][0]
            print(
                f"Regression Alert:   id={ev['id']} severity={ev['severity']} method={ev['detection_method']} "
                f"baseline={ev.get('baseline_value')} candidate={ev.get('candidate_value')} delta={ev.get('delta_value')}"
            )
            print(f"Attribution Cause:  {ev.get('root_cause_analysis', {}).get('primary_cause')}")
        failing_sessions = [s for s in run_sessions.get("sessions", []) if s.get("status") == "FAILED"]
        if failing_sessions:
            print(f"Sample Evidence:    case={failing_sessions[0].get('case_key')} score={failing_sessions[0].get('score')} evidence={failing_sessions[0].get('evidence')}")
        print(f"Report Summary:     {json.dumps(report.get('summary', {}).get('spc', {}), indent=None)}")
        print(f"Total Demo Time:    {(time.perf_counter() - t_total_start):.2f}s")


if __name__ == "__main__":
    asyncio.run(main())

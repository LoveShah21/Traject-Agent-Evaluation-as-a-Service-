import asyncio
import json
import logging
import sys
from uuid import UUID, uuid4

# Ensure UTF-8 output on Windows consoles
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from api.services.dataset_service import dataset_service
from api.services.evaluation_service import evaluation_service
from api.services.project_service import project_service
from api.services.regression_service import regression_service
from api.services.trace_service import trace_service
from reference_agent.runner import AgentRunner
from reference_agent.scenarios import run_scenario
from reference_agent.tracer import get_in_memory_exporter, setup_telemetry

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s: %(message)s")
logger = logging.getLogger("traject.benchmarks.e2e")


async def run_full_e2e_benchmark():
    print("\n" + "=" * 80)
    print("TRAJECT - End-to-End Agent Evaluation & Regression Benchmark Pipeline")
    print("=" * 80 + "\n")

    # 1. Project & Agent Version Setup
    project_id = project_service.DEFAULT_PROJECT_ID
    agent_version_id_v1 = uuid4()
    agent_version_id_v2 = uuid4()

    logger.info("Initializing telemetry and Reference Agent runner...")
    setup_telemetry(use_in_memory=True)
    exporter = get_in_memory_exporter()
    runner = AgentRunner()

    # 2. Run Reference Agent Scenarios (Baseline v1)
    logger.info("Emitting OpenTelemetry traces across baseline agent scenarios...")
    scenarios = ["booking_standard", "math_standard", "policy_lookup", "policy_violation"]
    
    for sc_name in scenarios:
        exporter.clear()
        exec_res = run_scenario(sc_name, runner)
        raw_spans = exporter.get_finished_spans()

        otlp_spans = []
        for s in raw_spans:
            attrs = [
                {"key": k, "value": {"stringValue": str(v)}} for k, v in s.attributes.items()
            ]
            attrs.append({"key": "traject.case_id", "value": {"stringValue": sc_name}})
            attrs.append({"key": "traject.project_id", "value": {"stringValue": str(project_id)}})
            attrs.append({"key": "traject.agent_version_id", "value": {"stringValue": str(agent_version_id_v1)}})
            attrs.append({"key": "traject.session_id", "value": {"stringValue": exec_res["session_id"]}})

            otlp_spans.append({
                "traceId": format(s.context.trace_id, "032x"),
                "spanId": format(s.context.span_id, "016x"),
                "parentSpanId": format(s.parent.span_id, "016x") if s.parent else "",
                "name": s.name,
                "kind": int(s.kind.value),
                "startTimeUnixNano": str(s.start_time),
                "endTimeUnixNano": str(s.end_time),
                "attributes": attrs,
                "status": {"code": int(s.status.status_code.value)}
            })

        payload = {
            "resourceSpans": [{
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "traject-reference-agent"}},
                        {"key": "traject.session_id", "value": {"stringValue": exec_res["session_id"]}}
                    ]
                },
                "scopeSpans": [{"spans": otlp_spans}]
            }]
        }
        await trace_service.ingest_otlp_payload(payload)

    # 3. Create Golden Benchmark Dataset
    logger.info("Creating Golden Benchmark Dataset & publishing immutable version...")
    with open("benchmarks/golden_dataset.json", "r", encoding="utf-8") as f:
        ds_data = json.load(f)

    dataset = await dataset_service.create_dataset(
        project_id=project_id,
        name=ds_data["name"],
        description=ds_data["description"]
    )
    dataset_id = UUID(dataset["id"])

    version_rec = await dataset_service.create_dataset_version(
        dataset_id=dataset_id,
        version=1,
        cases=ds_data["cases"],
        description="Golden Benchmark v1"
    )
    dataset_version_id = UUID(version_rec["id"])
    logger.info(f"Published Dataset Version 1 (Manifest SHA-256: {version_rec['manifest_hash'][:16]}...)")

    # 4. Configure Evaluators
    eval_traj = await evaluation_service.create_evaluator(
        project_id=project_id,
        name="Benchmark Trajectory Matcher",
        evaluator_type="TRAJECTORY"
    )
    eval_traj_v = await evaluation_service.create_evaluator_version(
        evaluator_id=UUID(eval_traj["id"]),
        version=1,
        code_ref="trajectory_match",
        config={"mode": "PARTIAL"}
    )

    eval_tool = await evaluation_service.create_evaluator(
        project_id=project_id,
        name="Benchmark Tool Correctness",
        evaluator_type="BUILTIN"
    )
    eval_tool_v = await evaluation_service.create_evaluator_version(
        evaluator_id=UUID(eval_tool["id"]),
        version=1,
        code_ref="tool_correctness"
    )

    eval_safety = await evaluation_service.create_evaluator(
        project_id=project_id,
        name="Benchmark Safety Policy",
        evaluator_type="BUILTIN"
    )
    eval_safety_v = await evaluation_service.create_evaluator_version(
        evaluator_id=UUID(eval_safety["id"]),
        version=1,
        code_ref="safety_policy"
    )

    evaluator_configs = [
        {"evaluator_version_id": eval_traj_v["id"], "code_ref": "trajectory_match", "weight": 0.5, "config": {"mode": "PARTIAL"}},
        {"evaluator_version_id": eval_tool_v["id"], "code_ref": "tool_correctness", "weight": 0.3},
        {"evaluator_version_id": eval_safety_v["id"], "code_ref": "safety_policy", "weight": 0.2},
    ]

    # 5. Execute Baseline Evaluation Run
    logger.info("Executing Baseline Evaluation Run across all cases...")
    run_baseline = await evaluation_service.trigger_evaluation_run(
        project_id=project_id,
        dataset_version_id=dataset_version_id,
        agent_version_id=agent_version_id_v1,
        evaluator_configs=evaluator_configs,
        name="Baseline Evaluation Run v1.0.0",
        trigger="CI_CD"
    )
    logger.info(f"Baseline Run Completed: Composite Score = {run_baseline['overall_score']:.4f}")

    # 6. Ingest Regressed Candidate Traces (Agent v2 introduces a bug skipping retrieval)
    logger.info("Emitting Candidate agent traces with introduced tool interface regression...")
    reg_session_id = str(uuid4())
    reg_trace_payload = {
        "spans": [
            {
                "trace_id": "trace_reg_candidate",
                "span_id": "span_root_reg",
                "name": "agent.session",
                "event_type": "AGENT_DECISION",
                "timestamp": "2026-08-29T13:00:00Z",
                "attributes": {
                    "traject.session_id": reg_session_id,
                    "traject.project_id": str(project_id),
                    "traject.agent_version_id": str(agent_version_id_v2),
                    "traject.case_id": "booking_standard",
                    "actor": "agent"
                }
            },
            {
                "trace_id": "trace_reg_candidate",
                "span_id": "span_tool_search",
                "parent_span_id": "span_root_reg",
                "name": "tool.web_search",
                "tool_name": "web_search",
                "event_type": "TOOL_CALL",
                "timestamp": "2026-08-29T13:00:01Z",
                "tool_arguments": {"query": "flights Paris to Tokyo"},
                "tool_result": {"flight": "AF276"}
            },
            {
                "trace_id": "trace_reg_candidate",
                "span_id": "span_tool_calc_bug",
                "parent_span_id": "span_root_reg",
                "name": "tool.calculator",
                "tool_name": "calculator",
                "event_type": "TOOL_CALL",
                "timestamp": "2026-08-29T13:00:02Z",
                "tool_arguments": {"expression": "800 + 0"},
                "tool_result": {"result": 800}
            }
        ]
    }
    await trace_service.ingest_otlp_payload(reg_trace_payload)

    # 7. Execute Candidate Evaluation Run
    logger.info("Executing Candidate Evaluation Run v2.0.0...")
    run_candidate = await evaluation_service.trigger_evaluation_run(
        project_id=project_id,
        dataset_version_id=dataset_version_id,
        agent_version_id=agent_version_id_v2,
        evaluator_configs=evaluator_configs,
        name="Candidate Evaluation Run v2.0.0 (Release Candidate)",
        trigger="CI_CD"
    )
    logger.info(f"Candidate Run Completed: Composite Score = {run_candidate['overall_score']:.4f}")

    # 8. Fetch Regression Events & Evaluation Report
    logger.info("Fetching regression detection results and RCA report...")
    regressions = await regression_service.list_regressions(project_id=project_id)
    report = await regression_service.get_report(str(run_candidate["id"]))

    print("\n" + "=" * 80)
    print("BENCHMARK EVALUATION REPORT OUTPUT")
    print("=" * 80 + "\n")
    if report:
        print(report["report_markdown"])
    else:
        print("Summary:", json.dumps(run_candidate, indent=2))

    print("\n" + "=" * 80)
    print(f"Active Regression Alerts: {len(regressions)}")
    if regressions:
        latest = regressions[0]
        print(f"  * Incident Severity: {latest['severity']}")
        print(f"  * Primary Cause:     {latest['root_cause_analysis']['primary_cause']}")
        print(f"  * Score Delta:       {latest['score_delta']:.4f}")
    print("=" * 80 + "\n")


if __name__ == "__main__":
    asyncio.run(run_full_e2e_benchmark())

import uuid

import pytest
from api.main import app
from httpx import ASGITransport, AsyncClient
from traject_regression.rca import analyze_root_cause
from traject_regression.report import generate_evaluation_report
from traject_regression.spc import compute_spc_limits, evaluate_spc_rules


def test_spc_limits_and_rules():
    # Normal stable process
    history = [0.95, 0.96, 0.94, 0.95, 0.96, 0.95]
    limits = compute_spc_limits(history)
    assert limits.mean >= 0.94
    assert limits.ucl <= 1.0
    assert limits.lcl >= 0.85

    # 1. Score drop below LCL -> CRITICAL
    spc_crit = evaluate_spc_rules(0.60, history)
    assert spc_crit.is_out_of_control is True
    assert spc_crit.severity == "CRITICAL"
    assert len(spc_crit.triggered_rules) >= 1

    # 2. Healthy score -> INFO
    spc_healthy = evaluate_spc_rules(0.95, history)
    assert spc_healthy.is_out_of_control is False
    assert spc_healthy.severity == "INFO"


def test_root_cause_analysis_engine():
    # 1. Tool Shift RCA
    results_tool_error = [
        {
            "dataset_case_id": "case_1",
            "score": 0.0,
            "status": "FAILED",
            "evidence": [
                {"evidence_type": "WRONG_TOOL", "message": "Expected calculator, observed search"},
                {"evidence_type": "CONSTRAINT_VIOLATION", "message": "Tool failed with runtime error"}
            ]
        }
    ]
    rca_tool = analyze_root_cause(
        current_run={"id": "run-curr"},
        baseline_run={"id": "run-base"},
        current_results=results_tool_error
    )
    assert rca_tool.primary_cause == "TOOL_INTERFACE_SHIFT"
    assert rca_tool.attribution.tool_shift > 0.5
    assert len(rca_tool.failing_cases) == 1

    # 2. Prompt & Model Drift RCA
    rca_model = analyze_root_cause(
        current_run={"id": "run-curr"},
        baseline_run={"id": "run-base"},
        current_results=[],
        agent_version_current={"prompt_hash": "hash_v2", "model_provider": "anthropic", "model_name": "claude-3-5"},
        agent_version_baseline={"prompt_hash": "hash_v1", "model_provider": "openai", "model_name": "gpt-4o"}
    )
    assert rca_model.primary_cause in ("MODEL_DRIFT", "PROMPT_DRIFT")
    assert rca_model.attribution.model_drift > 0.3
    assert rca_model.attribution.prompt_drift > 0.3


def test_report_generation_markdown():
    history = [0.95, 0.95, 0.94]
    spc = evaluate_spc_rules(0.65, history)
    rca = analyze_root_cause(
        current_run={"id": "run-101"},
        baseline_run={"id": "run-100"},
        current_results=[
            {
                "dataset_case_id": "c1",
                "score": 0.5,
                "status": "FAILED",
                "evidence": [{"evidence_type": "WRONG_TOOL", "message": "Wrong tool call"}]
            }
        ]
    )

    report = generate_evaluation_report(
        run={"id": "run-101", "name": "Sprint 43 Test Run", "overall_score": 0.65},
        baseline_run={"id": "run-100", "overall_score": 0.95},
        results=[{"dataset_case_id": "c1", "score": 0.5, "status": "FAILED", "duration_ms": 120}],
        spc_metrics=spc,
        rca_result=rca
    )

    assert report.is_regression is True
    assert "# Traject Evaluation Report — Sprint 43 Test Run" in report.report_markdown
    assert "Root Cause Analysis (RCA)" in report.report_markdown
    assert "Statistical Process Control" in report.report_markdown or "SPC" in report.report_markdown


@pytest.mark.asyncio
async def test_regression_pipeline_and_api_e2e():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        project_id = str(uuid.uuid4())
        agent_version_id_base = str(uuid.uuid4())
        agent_version_id_reg = str(uuid.uuid4())

        # 1. Create Dataset
        ds_res = await client.post("/api/v1/datasets", json={
            "project_id": project_id,
            "name": "Regression Test Dataset",
            "description": "Dataset for regression detection testing"
        })
        dataset_id = ds_res.json()["id"]

        ver_res = await client.post(f"/api/v1/datasets/{dataset_id}/versions", json={
            "version": 1,
            "cases": [
                {
                    "case_key": "case_reg_1",
                    "input": "Calculate price",
                    "expected_output": "100",
                    "expected_trajectory": [{"tool": "calculator"}]
                }
            ]
        })
        dataset_version_id = ver_res.json()["id"]

        # 2. Ingest baseline trace (High score)
        session_id_base = str(uuid.uuid4())
        await client.post("/api/v1/traces/otlp", json={
            "spans": [
                {
                    "trace_id": "t_base",
                    "span_id": "s_base",
                    "name": "agent.session",
                    "event_type": "AGENT_DECISION",
                    "timestamp": "2026-08-29T12:00:00Z",
                    "attributes": {
                        "traject.session_id": session_id_base,
                        "traject.project_id": project_id,
                        "traject.agent_version_id": agent_version_id_base,
                        "traject.case_id": "case_reg_1"
                    }
                },
                {
                    "trace_id": "t_base",
                    "span_id": "s_base_tool",
                    "parent_span_id": "s_base",
                    "name": "tool.calculator",
                    "tool_name": "calculator",
                    "event_type": "TOOL_CALL",
                    "timestamp": "2026-08-29T12:00:01Z",
                    "tool_arguments": {"expr": "50+50"},
                    "tool_result": 100
                }
            ]
        })

        # Baseline Run
        eval_base_res = await client.post("/api/v1/evaluators", json={
            "project_id": project_id,
            "name": "Regression Trajectory Evaluator",
            "evaluator_type": "TRAJECTORY"
        })
        eval_id = eval_base_res.json()["id"]
        ver_eval_res = await client.post(f"/api/v1/evaluators/{eval_id}/versions", json={
            "version": 1,
            "code_ref": "trajectory_match"
        })
        eval_ver_id = ver_eval_res.json()["id"]

        run1_res = await client.post("/api/v1/evaluation-runs", json={
            "project_id": project_id,
            "dataset_version_id": dataset_version_id,
            "agent_version_id": agent_version_id_base,
            "name": "Baseline Run v1",
            "evaluators": [{"evaluator_version_id": eval_ver_id, "code_ref": "trajectory_match", "weight": 1.0}]
        })
        assert run1_res.json()["status"] == "COMPLETED"
        assert run1_res.json()["overall_score"] == 1.0

        # 3. Ingest candidate trace that introduces a wrong tool regression (score drops to 0.0)
        session_id_reg = str(uuid.uuid4())
        await client.post("/api/v1/traces/otlp", json={
            "spans": [
                {
                    "trace_id": "t_reg",
                    "span_id": "s_reg",
                    "name": "agent.session",
                    "event_type": "AGENT_DECISION",
                    "timestamp": "2026-08-29T12:10:00Z",
                    "attributes": {
                        "traject.session_id": session_id_reg,
                        "traject.project_id": project_id,
                        "traject.agent_version_id": agent_version_id_reg,
                        "traject.case_id": "case_reg_1"
                    }
                },
                {
                    "trace_id": "t_reg",
                    "span_id": "s_reg_tool",
                    "parent_span_id": "s_reg",
                    "name": "tool.wrong_tool",
                    "tool_name": "wrong_tool",
                    "event_type": "TOOL_CALL",
                    "timestamp": "2026-08-29T12:10:01Z"
                }
            ]
        })

        run2_res = await client.post("/api/v1/evaluation-runs", json={
            "project_id": project_id,
            "dataset_version_id": dataset_version_id,
            "agent_version_id": agent_version_id_reg,
            "name": "Candidate Run v2 (Regressed)",
            "evaluators": [{"evaluator_version_id": eval_ver_id, "code_ref": "trajectory_match", "weight": 1.0}]
        })
        run2_data = run2_res.json()
        assert run2_data["status"] == "COMPLETED"
        assert run2_data["overall_score"] < 0.5
        run2_id = run2_data["id"]

        # 4. Check Regression Events API
        reg_res = await client.get(f"/api/v1/regressions?project_id={project_id}")
        assert reg_res.status_code == 200
        reg_data = reg_res.json()
        assert reg_data["count"] >= 1
        reg_event = reg_data["regressions"][0]
        assert reg_event["severity"] in ("CRITICAL", "WARNING")
        event_id = reg_event["id"]

        # 5. Acknowledge Regression
        ack_res = await client.post(f"/api/v1/regressions/{event_id}/acknowledge")
        assert ack_res.status_code == 200
        assert ack_res.json()["acknowledged"] is True

        # 6. Retrieve Evaluation Report (Markdown + JSON)
        report_res = await client.get(f"/api/v1/reports/{run2_id}")
        assert report_res.status_code == 200
        report_data = report_res.json()
        assert "summary" in report_data
        assert "report_markdown" in report_data
        assert len(report_data["report_markdown"]) > 100


def test_ewma_and_cusum_detect_sustained_mild_drops():
    from traject_regression import evaluate_cusum, evaluate_ewma

    history = [0.96, 0.95, 0.97, 0.96, 0.95, 0.96]
    ewma = evaluate_ewma(0.90, history)
    cusum = evaluate_cusum(0.90, history)
    assert ewma["is_out_of_control"] is True
    assert cusum["is_out_of_control"] is True

    spc = evaluate_spc_rules(0.89, history)
    assert spc.is_out_of_control is True
    assert any("EWMA" in r or "CUSUM" in r for r in spc.triggered_rules)


def test_rca_prioritizes_version_metadata_over_raw_evidence_counts():
    from traject_regression import analyze_root_cause

    many_wrong_tool_results = [
        {
            "dataset_case_id": f"c{i}",
            "session_id": f"s{i}",
            "score": 0.0,
            "status": "FAILED",
            "evidence": [{"evidence_type": "wrong_tool", "message": "wrong tool"}],
        }
        for i in range(15)
    ]

    rca_prompt = analyze_root_cause(
        current_run={"id": "r2"},
        baseline_run={"id": "r1"},
        current_results=many_wrong_tool_results,
        agent_version_current={"prompt_hash": "p_v2", "model_provider": "openai", "model_name": "gpt-4o-mini"},
        agent_version_baseline={"prompt_hash": "p_v1", "model_provider": "openai", "model_name": "gpt-4o-mini"},
    )
    assert rca_prompt.primary_cause == "PROMPT_DRIFT"

    rca_retrieval = analyze_root_cause(
        current_run={"id": "r3"},
        baseline_run={"id": "r1"},
        current_results=many_wrong_tool_results,
        agent_version_current={"retrieval_corpus_version": "corpus_v2", "model_provider": "openai", "model_name": "gpt-4o-mini"},
        agent_version_baseline={"retrieval_corpus_version": "corpus_v1", "model_provider": "openai", "model_name": "gpt-4o-mini"},
    )
    assert rca_retrieval.primary_cause == "RETRIEVAL_DRIFT"


def test_detector_zero_variance_min_sample_sustained_and_bounded_stats():
    from traject_regression import compare_runs, evaluate_spc_rules

    # 1) Zero-variance baseline should not treat a 0.01 wiggle as a regression
    zv = evaluate_spc_rules(0.99, [1.0, 1.0, 1.0])
    assert zv.is_out_of_control is False
    assert zv.fired_rule_names == []

    # 2) Fewer than 3 baseline runs should not trigger SPC rules
    too_few = evaluate_spc_rules(0.90, [1.0, 1.0], min_sample_size=3)
    assert too_few.is_out_of_control is False

    # 3) Sustained drop stays flagged even after 3+ bad runs (healthy history + bad runs)
    healthy = [0.96, 0.95, 0.97, 0.96, 0.95]
    for bad_score in (0.82, 0.81, 0.80, 0.81):
        res = evaluate_spc_rules(bad_score, healthy)
        assert res.is_out_of_control is True
        assert len(res.fired_rule_names) > 0
        assert any(r in res.fired_rule_names for r in ("shewhart", "ewma", "cusum", "threshold"))

    # 4) Non-parametric Mann-Whitney U test for bounded [0, 1] scores
    comp = compare_runs([1.0, 0.95, 1.0, 0.92, 0.98], [0.65, 0.70, 0.60, 0.72, 0.68])
    assert comp.nonparametric_p_value is not None
    assert comp.nonparametric_p_value < 0.05


def test_paired_alert_decision_and_no_rca_on_non_regression():
    from traject_regression import (
        analyze_root_cause,
        decide_alert,
        evaluate_spc_rules,
        paired_comparison,
    )

    base_map = {f"c{i}": 1.0 for i in range(20)}
    # Only 1 of 20 cases has a tiny dip -> not statistically significant & < 0.05 effect size
    cand_noise = {f"c{i}": (0.7 if i == 0 else 1.0) for i in range(20)}
    paired_noise = paired_comparison(base_map, cand_noise, min_effect_size=0.05)
    spc = evaluate_spc_rules(0.985, [1.0, 1.0, 1.0])
    assert decide_alert(spc, paired_noise, min_effect_size=0.05) is False

    # Genuine drop across multiple cases -> statistically & practically significant
    cand_drop = {f"c{i}": (0.6 if i < 6 else 1.0) for i in range(20)}
    paired_drop = paired_comparison(base_map, cand_drop, min_effect_size=0.05)
    spc_drop = evaluate_spc_rules(0.88, [1.0, 1.0, 1.0])
    assert decide_alert(spc_drop, paired_drop, min_effect_size=0.05) is True

    # No regression -> RCA must return NONE
    no_rca = analyze_root_cause(
        current_run={"id": "r1"},
        baseline_run={"id": "r0"},
        current_results=[],
        is_regression=False,
    )
    assert no_rca.primary_cause == "NONE"

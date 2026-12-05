from opentelemetry.trace import StatusCode
from reference_agent.runner import AgentRunner
from reference_agent.scenarios import BENCHMARK_SCENARIOS, run_all_scenarios, run_scenario
from reference_agent.tools import calculate, retrieve_context, web_search
from reference_agent.tracer import get_in_memory_exporter, setup_telemetry


def test_calculator_tool():
    # Valid operations
    res1 = calculate("25 * 4 + 10")
    assert res1["status"] == "success"
    assert res1["result"] == 110

    res2 = calculate("(100 - 20) / 4")
    assert res2["status"] == "success"
    assert res2["result"] == 20.0

    # Division by zero
    res3 = calculate("50 / 0")
    assert res3["status"] == "error"
    assert "Division by zero" in res3["error"]

    # Invalid syntax
    res4 = calculate("25 +* 4")
    assert res4["status"] == "error"


def test_search_tool():
    res = web_search("Paris Tokyo flight", max_results=2)
    assert res["status"] == "success"
    assert len(res["results"]) > 0
    assert "Tokyo" in res["results"][0]["snippet"]


def test_retrieval_tool():
    res = retrieve_context("baggage policy", collection="flight_policies")
    assert res["status"] == "success"
    assert len(res["documents"]) > 0
    assert "baggage" in res["documents"][0]["content"].lower()


def test_agent_runner_otel_spans_in_memory():
    # Setup telemetry in-memory exporter
    setup_telemetry(use_in_memory=True)
    exporter = get_in_memory_exporter()
    assert exporter is not None
    exporter.clear()

    runner = AgentRunner()
    result = run_scenario("booking_standard", runner)

    assert result["status"] == "OK"
    assert result["trace_id"] is not None
    assert len(result["trace_id"]) == 32  # standard 32-hex character trace_id

    spans = exporter.get_finished_spans()
    assert len(spans) >= 5  # root + planning + 3 tools + synthesis

    # Verify Root span
    root_span = [s for s in spans if s.name == "agent.session"][0]
    assert root_span.attributes["traject.project_id"] is not None
    assert root_span.attributes["traject.agent_version_id"] is not None
    assert root_span.attributes["traject.case_id"] == "booking_001"
    assert root_span.status.status_code == StatusCode.OK

    root_span_id = root_span.context.span_id

    # Verify child spans are linked to root span
    tool_spans = [s for s in spans if s.name.startswith("tool.")]
    assert len(tool_spans) == 3
    for tool_span in tool_spans:
        assert tool_span.parent.span_id == root_span_id

    tool_names = [s.attributes.get("tool.name") for s in tool_spans]
    assert "web_search" in tool_names
    assert "retrieval" in tool_names
    assert "calculator" in tool_names


def test_agent_runner_error_scenario_spans():
    setup_telemetry(use_in_memory=True)
    exporter = get_in_memory_exporter()
    exporter.clear()

    runner = AgentRunner()
    result = run_scenario("math_error", runner)

    assert result["status"] == "ERROR"
    spans = exporter.get_finished_spans()

    error_spans = [s for s in spans if s.status.status_code == StatusCode.ERROR]
    assert len(error_spans) >= 1
    calc_span = [s for s in spans if s.name == "tool.calculator"][0]
    assert calc_span.status.status_code == StatusCode.ERROR
    assert "Division by zero" in calc_span.attributes.get("error.message", "")


def test_all_scenarios_execute_cleanly():
    setup_telemetry(use_in_memory=True)
    runner = AgentRunner()
    results = run_all_scenarios(runner)
    assert len(results) == len(BENCHMARK_SCENARIOS)
    for res in results:
        assert "trace_id" in res
        assert "session_id" in res
        assert "output" in res


def test_seeded_perturbations_are_deterministic_and_cover_all_types():
    from reference_agent.perturbations import (
        PerturbationConfig,
        PerturbationType,
        apply_perturbation,
    )

    plan = [
        {"tool": "web_search", "args": {"query": "test"}},
        {"tool": "retrieval", "args": {"query": "policy", "collection": "flight_policies"}},
        {"tool": "calculator", "args": {"expression": "1+1"}},
    ]

    for p_type in PerturbationType:
        cfg = PerturbationConfig(kind=p_type, severity=1.0, seed=123)
        r1 = apply_perturbation(plan, cfg, case_index=1)
        r2 = apply_perturbation(plan, cfg, case_index=1)
        assert r1 == r2
        if p_type == PerturbationType.MODEL_SWAP:
            assert r1["model_name"] != "gpt-4o-mini"
        elif p_type == PerturbationType.PROMPT_CHANGE:
            assert r1["prompt_hash"] != "prompt_v1_baseline"


def test_noise_perturbation_creates_benign_variation():
    from reference_agent.perturbations import (
        PerturbationConfig,
        PerturbationType,
        apply_perturbation,
    )

    plan = [
        {"tool": "web_search", "args": {"query": "test"}},
        {"tool": "retrieval", "args": {"query": "policy", "collection": "flight_policies"}},
        {"tool": "calculator", "args": {"expression": "1+1"}},
    ]
    cfg = PerturbationConfig(kind=PerturbationType.NOISE, severity=0.8, seed=77)
    saw_extra_or_alias = False
    saw_prefix = False
    for idx in range(50):
        out = apply_perturbation(plan, cfg, case_index=idx)
        tools = [s["tool"] for s in out["steps"]]
        if len(tools) > 3 or "search_web" in tools:
            saw_extra_or_alias = True
        if out.get("output_prefix"):
            saw_prefix = True
    assert saw_extra_or_alias
    assert saw_prefix

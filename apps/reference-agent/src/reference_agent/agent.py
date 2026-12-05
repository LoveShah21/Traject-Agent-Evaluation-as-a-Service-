import argparse
import json
import logging

from reference_agent.config import agent_config
from reference_agent.perturbations import PerturbationConfig, PerturbationType
from reference_agent.runner import AgentRunner
from reference_agent.scenarios import BENCHMARK_SCENARIOS, run_all_scenarios, run_scenario
from reference_agent.tracer import setup_telemetry

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s [%(name)s]: %(message)s")
logger = logging.getLogger("reference_agent")


def main():
    parser = argparse.ArgumentParser(description="Traject Reference Agent - OTel Trace Generator")
    parser.add_argument("--task", type=str, help="Custom task input string for the agent")
    parser.add_argument("--case-id", type=str, help="Custom dataset case ID tag")
    parser.add_argument("--scenario", type=str, choices=list(BENCHMARK_SCENARIOS.keys()), help="Run a pre-packaged benchmark scenario")
    parser.add_argument("--all-scenarios", action="store_true", help="Run all benchmark scenarios")
    parser.add_argument("--endpoint", type=str, default=agent_config.OTEL_EXPORTER_OTLP_ENDPOINT, help="OTLP HTTP endpoint (e.g. http://localhost:4318)")
    parser.add_argument("--in-memory", action="store_true", help="Use in-memory trace exporter (no OTel Collector needed)")
    parser.add_argument("--perturbation", type=str, default="none", choices=[p.value for p in PerturbationType], help="Perturbation type")
    parser.add_argument("--severity", type=float, default=0.0, help="Perturbation severity (0.0 to 1.0)")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for perturbations")

    args = parser.parse_args()

    # Setup telemetry provider
    setup_telemetry(endpoint=args.endpoint, use_in_memory=args.in_memory)
    runner = AgentRunner()
    pert = PerturbationConfig(kind=PerturbationType(args.perturbation), severity=args.severity, seed=args.seed)

    if args.all_scenarios:
        logger.info("Executing all reference agent scenarios...")
        results = run_all_scenarios(runner)
        print(json.dumps(results, indent=2))
    elif args.scenario:
        logger.info(f"Executing scenario: {args.scenario}")
        res = run_scenario(args.scenario, runner, custom_case_id=args.case_id)
        print(json.dumps(res, indent=2))
    elif args.task:
        logger.info(f"Executing custom task: {args.task}")
        res = runner.execute_session(task_input=args.task, case_id=args.case_id, perturbation=pert)
        print(json.dumps(res, indent=2))
    else:
        logger.info("No specific task or scenario requested. Running default booking scenario...")
        res = run_scenario("booking_standard", runner)
        print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()

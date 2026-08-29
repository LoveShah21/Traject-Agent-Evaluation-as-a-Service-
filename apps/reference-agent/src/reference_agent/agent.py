"""Traject Reference Agent.
Emits OpenTelemetry spans for agent trajectories to test ingestion and evaluation.
"""
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("reference_agent")


def run_demo():
    logger.info("Traject Reference Agent initialized.")


if __name__ == "__main__":
    run_demo()

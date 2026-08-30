import json
import logging
from typing import Any, Dict
from uuid import UUID
from api.services.evaluation_service import evaluation_service

logger = logging.getLogger("traject.worker.eval_tasks")


async def process_evaluation_run_task(task_data: Dict[str, Any]) -> None:
    """Consumes an evaluation run request from worker queue and executes evaluation."""
    try:
        run_id = UUID(task_data["run_id"])
        dataset_version_id = UUID(task_data["dataset_version_id"])
        agent_version_id = UUID(task_data["agent_version_id"])
        evaluator_configs = task_data.get("evaluator_configs", [])

        logger.info(f"Worker starting execution for evaluation run {run_id}")
        await evaluation_service.execute_evaluation_run(
            run_id=run_id,
            dataset_version_id=dataset_version_id,
            agent_version_id=agent_version_id,
            evaluator_configs=evaluator_configs
        )
        logger.info(f"Worker completed evaluation run {run_id}")
    except Exception as e:
        logger.error(f"Error processing evaluation task: {e}", exc_info=True)

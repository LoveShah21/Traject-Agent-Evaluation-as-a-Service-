import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict
from uuid import UUID

from api.core.database import db_manager as api_db_manager
from api.services.evaluation_service import evaluation_service

from worker.config import worker_settings

logger = logging.getLogger("traject.worker.eval_tasks")


async def process_eval_stream_message(message_data: Dict[str, Any]) -> None:
    """Processes an asynchronous evaluation run job from REDIS_EVAL_STREAM_KEY."""
    run_id_str = message_data.get("run_id")
    if not run_id_str:
        logger.warning("Received eval stream message without run_id: %s", message_data)
        return

    run_id = UUID(str(run_id_str))
    dataset_version_id = UUID(str(message_data["dataset_version_id"]))
    agent_version_id = UUID(str(message_data["agent_version_id"]))
    raw_evaluators = message_data.get("evaluators", "[]")
    evaluator_configs = json.loads(raw_evaluators) if isinstance(raw_evaluators, str) else raw_evaluators
    attempt = int(message_data.get("attempt", 1))

    try:
        await evaluation_service.execute_evaluation_run(
            run_id=run_id,
            dataset_version_id=dataset_version_id,
            agent_version_id=agent_version_id,
            evaluator_configs=evaluator_configs,
        )
        logger.info("Worker completed evaluation run %s on attempt %d", run_id, attempt)
    except Exception as exc:
        logger.error(
            "Evaluation run %s failed on attempt %d/%d: %s",
            run_id,
            attempt,
            worker_settings.MAX_EVAL_RETRIES,
            exc,
            exc_info=True,
        )
        redis_client = api_db_manager.redis_client
        if attempt < worker_settings.MAX_EVAL_RETRIES and redis_client is not None:
            # Reset status to PENDING for the retry attempt
            if api_db_manager.pg_pool:
                async with api_db_manager.pg_pool.acquire() as conn:
                    await conn.execute(
                        "UPDATE evaluation.evaluation_runs SET status = 'PENDING', completed_at = NULL WHERE id = $1;",
                        run_id,
                    )
            await redis_client.xadd(
                worker_settings.REDIS_EVAL_STREAM_KEY,
                {
                    **{k: str(v) for k, v in message_data.items()},
                    "attempt": str(attempt + 1),
                },
            )
            logger.info("Re-enqueued evaluation run %s for attempt %d", run_id, attempt + 1)
        elif redis_client is not None:
            await redis_client.xadd(
                worker_settings.REDIS_EVAL_DLQ_KEY,
                {
                    "run_id": str(run_id),
                    "project_id": str(message_data.get("project_id", "")),
                    "dataset_version_id": str(dataset_version_id),
                    "agent_version_id": str(agent_version_id),
                    "attempts": str(attempt),
                    "error": str(exc),
                    "failed_at": datetime.now(timezone.utc).isoformat(),
                },
            )
            logger.error("Dead-lettered evaluation run %s to %s", run_id, worker_settings.REDIS_EVAL_DLQ_KEY)

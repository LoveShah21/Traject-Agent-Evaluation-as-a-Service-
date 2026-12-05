import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict

from api.services.trace_service import trace_service
from traject_trajectory.normalizer import parse_otlp_resource_spans

from worker.config import worker_settings

logger = logging.getLogger("traject.worker.trace_tasks")


async def process_trace_stream_message(message_data: Dict[str, Any]) -> None:
    """Processes an enqueued trace batch message from Redis Stream with retry and DLQ."""
    raw_payload_str = message_data.get("payload")
    if not raw_payload_str:
        return

    attempt = int(message_data.get("attempt", 1))
    try:
        payload = json.loads(raw_payload_str)
        flat_spans = parse_otlp_resource_spans(payload)
        if flat_spans:
            await trace_service.process_and_store_spans(flat_spans)
            logger.info(f"Worker successfully processed {len(flat_spans)} spans from stream")
    except Exception as exc:
        logger.error(
            "Error processing trace stream message on attempt %d/%d: %s",
            attempt,
            worker_settings.MAX_EVAL_RETRIES,
            exc,
            exc_info=True,
        )
        from api.core.database import db_manager as api_db_manager

        redis_client = api_db_manager.redis_client
        if attempt < worker_settings.MAX_EVAL_RETRIES and redis_client is not None:
            await redis_client.xadd(
                worker_settings.REDIS_STREAM_KEY,
                {
                    **{k: str(v) for k, v in message_data.items()},
                    "attempt": str(attempt + 1),
                },
            )
            logger.info("Re-enqueued trace batch for attempt %d", attempt + 1)
        elif redis_client is not None:
            await redis_client.xadd(
                worker_settings.REDIS_TRACE_DLQ_KEY,
                {
                    "payload": raw_payload_str[:4000],
                    "attempts": str(attempt),
                    "error": str(exc),
                    "failed_at": datetime.now(timezone.utc).isoformat(),
                },
            )
            logger.error("Dead-lettered trace batch to %s", worker_settings.REDIS_TRACE_DLQ_KEY)

import json
import logging
from typing import Any, Dict

from api.services.trace_service import trace_service
from traject_trajectory.normalizer import parse_otlp_resource_spans

logger = logging.getLogger("traject.worker.trace_tasks")


async def process_trace_stream_message(message_data: Dict[str, Any]) -> None:
    """Processes an enqueued trace batch message from Redis Stream."""
    raw_payload_str = message_data.get("payload")
    if not raw_payload_str:
        return

    try:
        payload = json.loads(raw_payload_str)
        flat_spans = parse_otlp_resource_spans(payload)
        if flat_spans:
            await trace_service.process_and_store_spans(flat_spans)
            logger.info(f"Worker successfully processed {len(flat_spans)} spans from stream")
    except Exception as e:
        logger.error(f"Error processing trace stream message: {e}", exc_info=True)

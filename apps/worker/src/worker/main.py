import asyncio
import logging
import signal

from worker.config import worker_settings
from worker.database import db_manager
from worker.tasks.trace_tasks import process_trace_stream_message

logging.basicConfig(level=worker_settings.LOG_LEVEL.upper(), format="[%(asctime)s] %(levelname)s [%(name)s]: %(message)s")
logger = logging.getLogger("traject.worker")


class TrajectWorker:
    def __init__(self):
        self.is_running = True

    async def setup_redis_consumer_group(self):
        """Ensures the Redis Stream consumer group exists."""
        if not db_manager.redis_client:
            return
        try:
            await db_manager.redis_client.xgroup_create(
                worker_settings.REDIS_STREAM_KEY,
                worker_settings.REDIS_CONSUMER_GROUP,
                id="0",
                mkstream=True
            )
            logger.info(f"Created consumer group '{worker_settings.REDIS_CONSUMER_GROUP}' on stream '{worker_settings.REDIS_STREAM_KEY}'")
        except Exception as e:
            if "BUSYGROUP" in str(e):
                logger.info(f"Consumer group '{worker_settings.REDIS_CONSUMER_GROUP}' already exists")
            else:
                logger.warning(f"Consumer group creation warning: {e}")

    async def start(self):
        logger.info("Initializing worker database connections...")
        await db_manager.init_postgres()
        db_manager.init_clickhouse()
        await db_manager.init_redis()

        await self.setup_redis_consumer_group()
        logger.info(f"Starting Traject Worker consumer loop [group={worker_settings.REDIS_CONSUMER_GROUP}, consumer={worker_settings.REDIS_CONSUMER_NAME}]...")

        while self.is_running:
            try:
                if db_manager.redis_client:
                    # Read from Redis stream using Consumer Group
                    entries = await db_manager.redis_client.xreadgroup(
                        groupname=worker_settings.REDIS_CONSUMER_GROUP,
                        consumername=worker_settings.REDIS_CONSUMER_NAME,
                        streams={worker_settings.REDIS_STREAM_KEY: ">"},
                        count=10,
                        block=1000
                    )
                    if entries:
                        for stream_name, messages in entries:
                            for message_id, message_data in messages:
                                await process_trace_stream_message(message_data)
                                await db_manager.redis_client.xack(
                                    worker_settings.REDIS_STREAM_KEY,
                                    worker_settings.REDIS_CONSUMER_GROUP,
                                    message_id
                                )
                else:
                    await asyncio.sleep(1)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in worker consumer loop: {e}")
                await asyncio.sleep(2)

        logger.info("Traject Worker stopped cleanly.")
        await db_manager.close()

    def stop(self):
        logger.info("Stopping Traject Worker...")
        self.is_running = False


async def main():
    worker = TrajectWorker()
    loop = asyncio.get_running_loop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, worker.stop)
        except NotImplementedError:
            pass

    await worker.start()


if __name__ == "__main__":
    asyncio.run(main())

import asyncio
import logging
import signal

from api.core.database import db_manager as api_db_manager

from worker.config import worker_settings
from worker.database import db_manager
from worker.tasks.eval_tasks import process_eval_stream_message
from worker.tasks.trace_tasks import process_trace_stream_message

logging.basicConfig(level=worker_settings.LOG_LEVEL.upper(), format="[%(asctime)s] %(levelname)s [%(name)s]: %(message)s")
logger = logging.getLogger("traject.worker")


class TrajectWorker:
    def __init__(self):
        self.is_running = True

    async def setup_redis_consumer_group(self):
        """Ensures the Redis Stream consumer groups exist for trace and eval streams."""
        if not db_manager.redis_client:
            return
        for stream_key in (worker_settings.REDIS_STREAM_KEY, worker_settings.REDIS_EVAL_STREAM_KEY):
            try:
                await db_manager.redis_client.xgroup_create(
                    stream_key,
                    worker_settings.REDIS_CONSUMER_GROUP,
                    id="0",
                    mkstream=True
                )
                logger.info(
                    "Created consumer group '%s' on stream '%s'",
                    worker_settings.REDIS_CONSUMER_GROUP,
                    stream_key,
                )
            except Exception as e:
                if "BUSYGROUP" in str(e):
                    logger.info(
                        "Consumer group '%s' already exists on '%s'",
                        worker_settings.REDIS_CONSUMER_GROUP,
                        stream_key,
                    )
                else:
                    logger.warning(f"Consumer group creation warning for {stream_key}: {e}")

    async def start(self):
        logger.info("Initializing worker database connections...")
        await db_manager.init_postgres()
        db_manager.init_clickhouse()
        await db_manager.init_redis()

        # Share connections with api.core.database.db_manager so shared services use live DBs
        api_db_manager.pg_pool = db_manager.pg_pool
        api_db_manager.ch_client = db_manager.ch_client
        api_db_manager.redis_client = db_manager.redis_client

        await self.setup_redis_consumer_group()
        logger.info(
            "Starting Traject Worker consumer loop [group=%s, consumer=%s]...",
            worker_settings.REDIS_CONSUMER_GROUP,
            worker_settings.REDIS_CONSUMER_NAME,
        )

        while self.is_running:
            try:
                if db_manager.redis_client:
                    entries = await db_manager.redis_client.xreadgroup(
                        groupname=worker_settings.REDIS_CONSUMER_GROUP,
                        consumername=worker_settings.REDIS_CONSUMER_NAME,
                        streams={
                            worker_settings.REDIS_STREAM_KEY: ">",
                            worker_settings.REDIS_EVAL_STREAM_KEY: ">",
                        },
                        count=10,
                        block=1000
                    )
                    if entries:
                        for stream_name, messages in entries:
                            for message_id, message_data in messages:
                                if stream_name == worker_settings.REDIS_EVAL_STREAM_KEY:
                                    await process_eval_stream_message(message_data)
                                else:
                                    await process_trace_stream_message(message_data)
                                await db_manager.redis_client.xack(
                                    stream_name,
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
        api_db_manager.pg_pool = None
        api_db_manager.ch_client = None
        api_db_manager.redis_client = None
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

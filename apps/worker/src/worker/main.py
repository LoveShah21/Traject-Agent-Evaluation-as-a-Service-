import asyncio
import logging
import signal
from worker.config import worker_settings

logging.basicConfig(level=worker_settings.LOG_LEVEL.upper())
logger = logging.getLogger("traject.worker")


class TrajectWorker:
    def __init__(self):
        self.is_running = True

    async def start(self):
        logger.info("Starting Traject Worker daemon...")
        while self.is_running:
            try:
                # Polling / heartbeat loop for background tasks
                await asyncio.sleep(1)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in worker loop: {e}")
                await asyncio.sleep(2)
        logger.info("Traject Worker stopped.")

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
            # Windows signal handler fallback
            pass

    await worker.start()


if __name__ == "__main__":
    asyncio.run(main())

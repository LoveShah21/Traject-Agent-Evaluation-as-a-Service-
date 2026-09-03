import logging
from typing import Optional

import asyncpg
import clickhouse_connect
import redis.asyncio as redis
from traject_schemas.serialization import json_dumps, json_loads

from worker.config import worker_settings

logger = logging.getLogger(__name__)


async def register_json_codecs(conn: asyncpg.Connection) -> None:
    """Makes `json`/`jsonb` columns round-trip as native Python objects."""
    for type_name in ("jsonb", "json"):
        await conn.set_type_codec(
            type_name,
            encoder=json_dumps,
            decoder=json_loads,
            schema="pg_catalog",
        )


class WorkerDatabaseManager:
    """Self-contained database manager for the Traject worker process."""

    def __init__(self):
        self.pg_pool: Optional[asyncpg.Pool] = None
        self.ch_client = None
        self.redis_client: Optional[redis.Redis] = None

    async def init_postgres(self):
        try:
            self.pg_pool = await asyncpg.create_pool(
                user=worker_settings.POSTGRES_USER,
                password=worker_settings.POSTGRES_PASSWORD,
                database=worker_settings.POSTGRES_DB,
                host=worker_settings.POSTGRES_HOST,
                port=worker_settings.POSTGRES_PORT,
                min_size=1,
                max_size=5,
                init=register_json_codecs,
            )
            logger.info("Worker: PostgreSQL connection pool established")
        except Exception as e:
            logger.warning(f"Worker: PostgreSQL connection failed: {e}")

    def init_clickhouse(self):
        try:
            self.ch_client = clickhouse_connect.get_client(
                host=worker_settings.CLICKHOUSE_HOST,
                port=worker_settings.CLICKHOUSE_PORT,
                username=worker_settings.CLICKHOUSE_USER,
                password=worker_settings.CLICKHOUSE_PASSWORD,
                database=worker_settings.CLICKHOUSE_DB,
            )
            logger.info("Worker: ClickHouse client initialized")
        except Exception as e:
            logger.warning(f"Worker: ClickHouse connection failed: {e}")

    async def init_redis(self):
        try:
            self.redis_client = redis.Redis(
                host=worker_settings.REDIS_HOST,
                port=worker_settings.REDIS_PORT,
                decode_responses=True,
            )
            await self.redis_client.ping()
            logger.info("Worker: Redis connection established")
        except Exception as e:
            logger.warning(f"Worker: Redis connection failed: {e}")

    async def close(self):
        if self.pg_pool:
            await self.pg_pool.close()
        if self.ch_client:
            self.ch_client.close()
        if self.redis_client:
            await self.redis_client.close()


db_manager = WorkerDatabaseManager()

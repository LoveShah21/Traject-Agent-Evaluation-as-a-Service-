import asyncio
import logging
from typing import Optional
import asyncpg
import clickhouse_connect
import redis.asyncio as redis
from api.config import settings
from traject_schemas.serialization import json_dumps, json_loads

logger = logging.getLogger(__name__)


async def register_json_codecs(conn: asyncpg.Connection) -> None:
    """Makes `json`/`jsonb` columns round-trip as native Python objects.

    Without this asyncpg hands back the raw JSON text, so every consumer of a
    JSONB column (expected_trajectory, constraints, evaluator config, evidence
    values, metadata) receives a string instead of a dict/list.
    """
    for type_name in ("jsonb", "json"):
        await conn.set_type_codec(
            type_name,
            encoder=json_dumps,
            decoder=json_loads,
            schema="pg_catalog",
        )


class DatabaseManager:
    def __init__(self):
        self.pg_pool: Optional[asyncpg.Pool] = None
        self.ch_client = None
        self.redis_client: Optional[redis.Redis] = None

    async def init_postgres(self):
        try:
            self.pg_pool = await asyncpg.create_pool(
                user=settings.POSTGRES_USER,
                password=settings.POSTGRES_PASSWORD,
                database=settings.POSTGRES_DB,
                host=settings.POSTGRES_HOST,
                port=settings.POSTGRES_PORT,
                min_size=2,
                max_size=10,
                init=register_json_codecs,
            )
            logger.info("PostgreSQL connection pool established")
        except Exception as e:
            logger.warning(f"PostgreSQL connection failed during startup: {e}")

    def init_clickhouse(self):
        try:
            self.ch_client = clickhouse_connect.get_client(
                host=settings.CLICKHOUSE_HOST,
                port=settings.CLICKHOUSE_PORT,
                username=settings.CLICKHOUSE_USER,
                password=settings.CLICKHOUSE_PASSWORD,
                database=settings.CLICKHOUSE_DB,
            )
            logger.info("ClickHouse client initialized")
        except Exception as e:
            logger.warning(f"ClickHouse connection failed during startup: {e}")

    async def init_redis(self):
        try:
            self.redis_client = redis.Redis(
                host=settings.REDIS_HOST,
                port=settings.REDIS_PORT,
                decode_responses=True,
            )
            await self.redis_client.ping()
            logger.info("Redis connection established")
        except Exception as e:
            logger.warning(f"Redis connection failed during startup: {e}")

    async def close(self):
        if self.pg_pool:
            await self.pg_pool.close()
        if self.ch_client:
            self.ch_client.close()
        if self.redis_client:
            await self.redis_client.close()


db_manager = DatabaseManager()

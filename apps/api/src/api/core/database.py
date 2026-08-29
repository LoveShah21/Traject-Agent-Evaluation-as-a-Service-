import asyncio
import logging
from typing import Optional
import asyncpg
import clickhouse_connect
import redis.asyncio as redis
from api.config import settings

logger = logging.getLogger(__name__)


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

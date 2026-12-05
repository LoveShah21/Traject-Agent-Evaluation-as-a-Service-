from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "info"

    # PostgreSQL
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "traject"
    POSTGRES_PASSWORD: str = "traject_secret"
    POSTGRES_DB: str = "traject"
    DATABASE_URL: str = "postgresql+asyncpg://traject:traject_secret@localhost:5432/traject"

    # ClickHouse
    CLICKHOUSE_HOST: str = "localhost"
    CLICKHOUSE_PORT: int = 8123
    CLICKHOUSE_NATIVE_PORT: int = 9000
    CLICKHOUSE_USER: str = "default"
    CLICKHOUSE_PASSWORD: str = ""
    CLICKHOUSE_DB: str = "traject"

    # Redis
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_STREAM_KEY: str = "traject:traces:stream"
    REDIS_TRACE_DLQ_KEY: str = "traject:traces:dlq"
    REDIS_EVAL_STREAM_KEY: str = "traject:evals:stream"
    REDIS_EVAL_DLQ_KEY: str = "traject:evals:dlq"
    REDIS_CONSUMER_GROUP: str = "traject_worker_group"
    REDIS_CONSUMER_NAME: str = "worker_1"
    MAX_EVAL_RETRIES: int = 3

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


worker_settings = WorkerSettings()

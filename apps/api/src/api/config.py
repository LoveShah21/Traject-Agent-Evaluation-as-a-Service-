from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "info"
    PORT: int = 8000
    API_HOST: str = "0.0.0.0"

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
    REDIS_EVAL_STREAM_KEY: str = "traject:evals:stream"
    REDIS_CONSUMER_GROUP: str = "traject_worker_group"

    # Object storage (S3-compatible; MinIO locally) — DATABASE_DESIGN.md §5
    OBJECT_STORAGE_ENDPOINT: str = "http://localhost:9002"
    OBJECT_STORAGE_ACCESS_KEY: str = "traject"
    OBJECT_STORAGE_SECRET_KEY: str = "traject_secret"
    OBJECT_STORAGE_BUCKET: str = "traject-reports"
    OBJECT_STORAGE_REGION: str = "us-east-1"

    # Authentication / RBAC — SYSTEM_DESIGN.md §15, PRD §19 (FR-13).
    # Only set AUTH_ENABLED=false for single-user local development; it removes
    # every authorization check.
    AUTH_ENABLED: bool = True

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()

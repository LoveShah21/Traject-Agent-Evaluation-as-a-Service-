from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentConfig(BaseSettings):
    # OTel Collector Endpoint
    OTEL_EXPORTER_OTLP_ENDPOINT: str = "http://localhost:4318/v1/traces"
    OTEL_SERVICE_NAME: str = "traject-reference-agent"
    OTEL_INSECURE: bool = True

    # Traject Metadata Tags
    PROJECT_ID: str = "00000000-0000-0000-0000-000000000001"
    AGENT_VERSION_ID: str = "00000000-0000-0000-0000-000000000001"
    AGENT_NAME: str = "traject-reference-agent"
    AGENT_VERSION: str = "v1.0.0"

    # LLM Settings
    LLM_PROVIDER: str = "mock"  # "mock", "openai", "anthropic"
    OPENAI_API_KEY: Optional[str] = None
    ANTHROPIC_API_KEY: Optional[str] = None
    DEFAULT_MODEL: str = "gpt-4o-mini"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


agent_config = AgentConfig()

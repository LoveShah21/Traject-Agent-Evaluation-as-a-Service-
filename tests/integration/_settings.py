"""Endpoint configuration for the live-stack integration suite.

Every value is overridable so the suite can run from the host (default) or from
a container attached to the compose network.
"""
import os
import socket

API_URL = os.environ.get("TRAJECT_API_URL", "http://localhost:8000").rstrip("/")
POSTGRES_DSN = os.environ.get(
    "TRAJECT_POSTGRES_DSN", "postgresql://traject:traject_secret@localhost:5432/traject"
)
CLICKHOUSE_URL = os.environ.get("TRAJECT_CLICKHOUSE_URL", "http://localhost:8123")
REDIS_HOST = os.environ.get("TRAJECT_REDIS_HOST", "localhost")
REDIS_PORT = int(os.environ.get("TRAJECT_REDIS_PORT", "6379"))
OTLP_ENDPOINT = os.environ.get(
    "TRAJECT_OTLP_ENDPOINT", "http://localhost:4318/v1/traces"
)
COLLECTOR_HEALTH_URL = os.environ.get(
    "TRAJECT_COLLECTOR_HEALTH_URL", "http://localhost:13133/"
)

OWNER_KEY = os.environ.get("TRAJECT_OWNER_API_KEY", "traject_dev_owner_key")
ENGINEER_KEY = os.environ.get("TRAJECT_ENGINEER_API_KEY", "traject_dev_engineer_key")
VIEWER_KEY = os.environ.get("TRAJECT_VIEWER_API_KEY", "traject_dev_viewer_key")

# Hostname the API container can use to reach this test process's webhook
# listener. Inside the compose network that is the test container's own name.
WEBHOOK_HOST = os.environ.get("TRAJECT_WEBHOOK_HOST", socket.gethostname())
WEBHOOK_PORT = int(os.environ.get("TRAJECT_WEBHOOK_PORT", "9099"))

PROPAGATION_TIMEOUT_SECONDS = 30



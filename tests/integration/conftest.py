"""Fixtures for the live-stack integration suite.

Everything here talks to the running docker-compose services over the network.
There is deliberately no in-memory fallback: if Postgres, ClickHouse, Redis, the
OTel Collector, object storage or the API is unreachable, these tests fail.
"""
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, List

import asyncpg
import httpx
import pytest
import pytest_asyncio

from _settings import (  # noqa: E402  (pytest puts this directory on sys.path)
    API_URL,
    CLICKHOUSE_URL,
    COLLECTOR_HEALTH_URL,
    ENGINEER_KEY,
    OTLP_ENDPOINT,
    POSTGRES_DSN,
    PROPAGATION_TIMEOUT_SECONDS,
    REDIS_HOST,
    REDIS_PORT,
    VIEWER_KEY,
    WEBHOOK_HOST,
    WEBHOOK_PORT,
)


def _fail_unreachable(name: str, detail: str) -> None:
    pytest.fail(
        f"Integration suite requires a running stack: {name} is unreachable ({detail}). "
        f"Start it with `docker compose up -d --build` and re-run.",
        pytrace=False,
    )


@pytest.fixture(autouse=True)
def _require_live_stack(request):
    """Applies the reachability gate to integration-marked tests only.

    The in-process suite in this directory predates the live suite and must keep
    running without infrastructure.
    """
    if request.node.get_closest_marker("integration") is None:
        return
    request.getfixturevalue("live_stack")


@pytest.fixture(scope="session")
def live_stack():
    """Hard-fails the suite unless every dependency is actually reachable."""
    # API + real readiness (which itself checks Postgres, ClickHouse, Redis, MinIO)
    try:
        res = httpx.get(f"{API_URL}/health/ready", timeout=10)
    except Exception as e:
        _fail_unreachable("the Traject API", f"{API_URL}: {e}")
    if res.status_code != 200:
        _fail_unreachable("the Traject API", f"/health/ready returned {res.status_code}")
    body = res.json()
    if body.get("status") != "ready":
        _fail_unreachable("platform dependencies", f"/health/ready reported {body}")
    for dependency, ok in body["checks"].items():
        if not ok:
            _fail_unreachable(dependency, "reported unhealthy by /health/ready")

    # ClickHouse over its own port, not just via the API.
    try:
        ch = httpx.post(CLICKHOUSE_URL, content="SELECT 1", timeout=10)
        assert ch.text.strip() == "1"
    except Exception as e:
        _fail_unreachable("ClickHouse", f"{CLICKHOUSE_URL}: {e}")

    # Redis reachable directly.
    try:
        with socket.create_connection((REDIS_HOST, REDIS_PORT), timeout=5):
            pass
    except Exception as e:
        _fail_unreachable("Redis", f"{REDIS_HOST}:{REDIS_PORT}: {e}")

    # OTel Collector health_check extension.
    try:
        col = httpx.get(COLLECTOR_HEALTH_URL, timeout=10)
        assert col.status_code == 200
    except Exception as e:
        _fail_unreachable("the OTel Collector", f"{COLLECTOR_HEALTH_URL}: {e}")

    yield


@pytest_asyncio.fixture(scope="function")
async def pg():
    """A direct asyncpg connection, with JSONB decoded like the app decodes it."""
    from traject_schemas.serialization import json_dumps, json_loads

    conn = await asyncpg.connect(POSTGRES_DSN)
    for type_name in ("jsonb", "json"):
        await conn.set_type_codec(
            type_name, encoder=json_dumps, decoder=json_loads, schema="pg_catalog"
        )
    try:
        yield conn
    finally:
        await conn.close()


@pytest_asyncio.fixture(scope="function")
async def engineer_client():
    """HTTP client authenticated as ENGINEER."""
    async with httpx.AsyncClient(
        base_url=API_URL,
        headers={"Authorization": f"Bearer {ENGINEER_KEY}"},
        timeout=60,
    ) as client:
        yield client


@pytest_asyncio.fixture(scope="function")
async def viewer_client():
    """HTTP client authenticated as VIEWER."""
    async with httpx.AsyncClient(
        base_url=API_URL,
        headers={"Authorization": f"Bearer {VIEWER_KEY}"},
        timeout=60,
    ) as client:
        yield client


@pytest_asyncio.fixture(scope="function")
async def anonymous_client():
    """HTTP client with no credentials at all."""
    async with httpx.AsyncClient(base_url=API_URL, timeout=60) as client:
        yield client


class _WebhookRecorder:
    """Records the real HTTP requests the platform's alert dispatcher sends."""

    def __init__(self):
        self.received: List[Dict[str, Any]] = []

    @property
    def url(self) -> str:
        return f"http://{WEBHOOK_HOST}:{WEBHOOK_PORT}/traject-alert"

    def wait_for(self, predicate, timeout: float = PROPAGATION_TIMEOUT_SECONDS):
        deadline = time.time() + timeout
        while time.time() < deadline:
            for entry in self.received:
                if predicate(entry):
                    return entry
            time.sleep(0.5)
        return None


@pytest.fixture(scope="session")
def webhook_recorder():
    """Runs a real HTTP listener the API container can POST to."""
    import json

    recorder = _WebhookRecorder()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                payload = {"_raw": raw.decode("utf-8", "replace")}
            recorder.received.append(
                {
                    "path": self.path,
                    "headers": dict(self.headers),
                    "payload": payload,
                }
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

        def log_message(self, *args):
            pass

    server = HTTPServer(("0.0.0.0", WEBHOOK_PORT), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield recorder
    finally:
        server.shutdown()
        server.server_close()

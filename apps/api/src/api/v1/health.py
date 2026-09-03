from fastapi import APIRouter, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from api.config import settings
from api.core.database import db_manager
from api.core.metrics import REGISTRY, refresh_queue_lag
from api.services.storage_service import storage_service

router = APIRouter()


@router.get("/health")
async def health_check():
    """Basic liveness probe."""
    return {"status": "ok", "service": "traject-api"}


@router.get("/health/ready")
async def readiness_check():
    """Readiness probe checking PostgreSQL, ClickHouse, and Redis."""
    checks = {
        "postgres": False,
        "clickhouse": False,
        "redis": False,
        "object_storage": False
    }

    if db_manager.pg_pool:
        try:
            async with db_manager.pg_pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
                checks["postgres"] = True
        except Exception:
            checks["postgres"] = False

    if db_manager.ch_client:
        try:
            res = db_manager.ch_client.command("SELECT 1")
            if res == 1:
                checks["clickhouse"] = True
        except Exception:
            checks["clickhouse"] = False

    if db_manager.redis_client:
        try:
            await db_manager.redis_client.ping()
            checks["redis"] = True
        except Exception:
            checks["redis"] = False

    try:
        checks["object_storage"] = storage_service.health()
    except Exception:
        checks["object_storage"] = False

    is_ready = all(checks.values())
    return {
        "status": "ready" if is_ready else "degraded",
        "checks": checks
    }


@router.get("/metrics", include_in_schema=False)
async def metrics():
    """Prometheus scrape endpoint (SYSTEM_DESIGN.md §16).

    Left unauthenticated alongside the health probes so a scraper inside the
    cluster can reach it; restrict it at the ingress rather than here.
    """
    await refresh_queue_lag(
        db_manager.redis_client,
        settings.REDIS_STREAM_KEY,
        settings.REDIS_CONSUMER_GROUP,
    )
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)

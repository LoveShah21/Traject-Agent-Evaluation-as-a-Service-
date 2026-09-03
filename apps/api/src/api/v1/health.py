from fastapi import APIRouter

from api.core.database import db_manager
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

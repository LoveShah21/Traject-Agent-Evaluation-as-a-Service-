import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.config import settings
from api.core.database import db_manager
from api.services.evaluation_service import evaluation_service
from api.services.project_service import project_service
from api.v1 import api_v1_router
from api.v1.health import router as root_health_router

logging.basicConfig(level=settings.LOG_LEVEL.upper())
logger = logging.getLogger("traject.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Initializing Traject API services...")
    try:
        if settings.DATABASE_URL or "POSTGRES_HOST" in settings.model_fields_set:
            await db_manager.init_postgres()
            db_manager.init_clickhouse()
            await db_manager.init_redis()
            await project_service.ensure_defaults()
            await evaluation_service.ensure_builtin_evaluators(project_service.DEFAULT_PROJECT_ID)
        yield
    finally:
        logger.info("Shutting down Traject API services...")
        await db_manager.close()


app = FastAPI(
    title="Traject API",
    description="Agent Evaluation-as-a-Service Platform Control & Query Plane",
    version="0.1.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(root_health_router, tags=["Health"])
app.include_router(api_v1_router)


@app.get("/")
async def root():
    return {
        "service": "Traject Agent Evaluation Platform",
        "version": "0.1.0",
        "docs_url": "/docs"
    }

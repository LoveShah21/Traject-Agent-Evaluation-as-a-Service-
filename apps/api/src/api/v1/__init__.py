from fastapi import APIRouter
from .health import router as health_router
from .traces import router as traces_router
from .sessions import router as sessions_router
from .projects import router as projects_router
from .datasets import router as datasets_router
from .evaluations import router as evaluations_router
from .regressions import router as regressions_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health_router, tags=["Health"])
api_v1_router.include_router(traces_router, tags=["Traces"])
api_v1_router.include_router(sessions_router, tags=["Sessions"])
api_v1_router.include_router(projects_router, tags=["Projects & Agents"])
api_v1_router.include_router(datasets_router, tags=["Datasets"])
api_v1_router.include_router(evaluations_router, tags=["Evaluation Runs"])
api_v1_router.include_router(regressions_router, tags=["Regressions & Reports"])

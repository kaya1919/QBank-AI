from fastapi import APIRouter

from app.api.routes import curriculum, health, sources

api_router = APIRouter()
api_router.include_router(health.router, prefix="/health", tags=["health"])
api_router.include_router(sources.router, prefix="/sources", tags=["sources"])
api_router.include_router(curriculum.router, tags=["curriculum"])


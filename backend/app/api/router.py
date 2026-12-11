from fastapi import APIRouter

from backend.app.api.routes import (
    curriculum,
    generator,
    health,
    images,
    questions,
    sources,
    stats,
)

api_router = APIRouter()
api_router.include_router(health.router, prefix="/health", tags=["health"])
api_router.include_router(images.router, prefix="/images", tags=["images"])
api_router.include_router(stats.router, tags=["stats"])
api_router.include_router(curriculum.router, tags=["academic"])
api_router.include_router(sources.router, prefix="/sources", tags=["sources"])
api_router.include_router(questions.router, prefix="/questions", tags=["questions"])
api_router.include_router(
    generator.router,
    prefix="/question-generator",
    tags=["question-generator"],
)

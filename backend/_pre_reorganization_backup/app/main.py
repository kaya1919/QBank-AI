from fastapi import FastAPI

from app.core.config import get_settings

settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.1.0")


@app.get("/health", tags=["system"])
def health_check() -> dict[str, str]:
    """Minimal readiness signal; database checks will be added with operational APIs."""
    return {"status": "ok", "environment": settings.app_env}

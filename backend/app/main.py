import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from backend.app.api.router import api_router
from backend.app.core.config import get_settings
from backend.app.db.migrate import DatabaseNotReady, check_database_schema

logger = logging.getLogger(__name__)
settings = get_settings()
logging.basicConfig(level=settings.log_level)
# httpx logs every request at INFO, which only adds noise around each Gemini call.
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Passive: the API only checks the database's structure. It never changes it.
    if settings.check_database_on_startup:
        try:
            check_database_schema(settings)
        except DatabaseNotReady as exc:
            logger.error("The API cannot start: %s", exc)
            raise
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.2.0",
    lifespan=lifespan,
)
app.include_router(api_router, prefix=settings.api_v1_prefix)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    # Details stay in the server log; clients get a message that exposes nothing internal.
    logger.exception("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "The server hit an unexpected error. Check the API log for details."},
    )

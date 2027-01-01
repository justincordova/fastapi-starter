from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version

import structlog
from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute

from app.core.config import Settings, get_settings
from app.core.database import Database
from app.core.errors import register_error_handlers
from app.core.logging import setup_logging
from app.core.middleware import add_middleware
from app.core.responses import error_docs
from app.modules.example.router import router as example_router
from app.modules.health.router import router as health_router

VERSION = version("fastapi-starter")

logger = structlog.stdlib.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logger.info("Starting", app=app.title, version=app.version)
    yield
    await app.state.database.close()
    logger.info("Stopped")


def operation_id(route: APIRoute) -> str:
    """Use function names as operation IDs, so generated clients get readable methods."""
    return route.name


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings)

    app = FastAPI(
        title=settings.app_name,
        version=VERSION,
        lifespan=lifespan,
        # Without a schema, /docs and /redoc are off too.
        openapi_url=None if settings.is_production else "/openapi.json",
        generate_unique_id_function=operation_id,
        responses=error_docs(422, 429, 500, 503),
    )
    app.state.database = Database(settings.database_url.get_secret_value())

    add_middleware(app, settings)
    register_error_handlers(app)

    api = APIRouter(prefix="/api")
    api.include_router(example_router)

    app.include_router(health_router)
    # Set here, not on the app, whose limit replies from outside the middleware above. A router or
    # route can pass its own `max_body_size`, for example to accept uploads.
    app.include_router(api, max_body_size=settings.max_body_bytes)

    @app.get("/", include_in_schema=False)
    async def info() -> dict[str, str]:
        return {"message": f"{settings.app_name} Server", "version": VERSION}

    return app


app = create_app()

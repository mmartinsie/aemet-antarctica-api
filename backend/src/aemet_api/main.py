"""FastAPI application entry point.

Run locally with:
    uvicorn aemet_api.main:create_app --factory --reload

We use an app factory (no module-level `app`) so that importing this module
never reads settings: tests can set environment variables first.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from aemet_api.api import router
from aemet_api.config import get_settings
from aemet_api.logging_config import setup_logging


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # One HTTP connection pool for the whole life of the app, closed on shutdown.
        with httpx.Client(
            base_url=settings.aemet_base_url, timeout=settings.aemet_timeout_seconds
        ) as client:
            app.state.http = client
            yield

    app = FastAPI(
        title="AEMET Antarctica API",
        description="Historical weather data from the Spanish Antarctic stations (AEMET OpenData).",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.include_router(router)

    @app.get("/health", tags=["ops"])
    def health() -> dict[str, str]:
        """Liveness check: the process is up and answering."""
        return {"status": "ok"}

    return app

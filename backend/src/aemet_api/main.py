"""FastAPI application entry point.

Run locally with:
    uvicorn aemet_api.main:create_app --factory --reload

We use an app factory (no module-level `app`) so that importing this module
never reads settings: tests can set environment variables first.
"""

import logging
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from aemet_api.api import router
from aemet_api.config import get_settings
from aemet_api.logging_config import setup_logging
from aemet_api.store import MeasurementStore

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # The cache schema is created at start-up: if the database cannot be opened, the
        # app does not start, instead of failing on the first request.
        store = MeasurementStore(settings.database_path)
        store.initialize()
        app.state.store = store
        logger.info("Cache database ready at %s", settings.database_path)

        # One HTTP connection pool for the whole life of the app, closed on shutdown.
        try:
            with httpx.Client(
                base_url=settings.aemet_base_url, timeout=settings.aemet_timeout_seconds
            ) as client:
                app.state.http = client
                yield
        finally:
            store.close()

    app = FastAPI(
        title="AEMET Antarctica API",
        description="Historical weather data from the Spanish Antarctic stations (AEMET OpenData).",
        version="0.1.0",
        lifespan=lifespan,
    )
    # The front-end runs on another origin (another port in development), so the browser
    # only lets it read our answers if we say that origin is allowed. Read-only API: GET.
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["GET"])
    app.include_router(router)

    @app.get("/health", tags=["ops"])
    def health() -> dict[str, str]:
        """Liveness check: the process is up and answering."""
        return {"status": "ok"}

    @app.get("/health/ready", tags=["ops"])
    def ready(request: Request) -> dict[str, str]:
        """Readiness check: the cache database answers.

        AEMET is not checked on purpose: when it is down we still serve cached data.
        """
        try:
            request.app.state.store.check()
        except sqlite3.Error as exc:
            logger.error("Cache database not available: %s", exc)
            raise HTTPException(status_code=503, detail="Cache database not available") from exc
        return {"status": "ready"}

    return app

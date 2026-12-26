"""Application factory giving every service the same health, auth and metrics."""

import asyncio
import logging
import math
import os
from contextlib import asynccontextmanager
from typing import Any, Awaitable, Callable, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_fastapi_instrumentator import Instrumentator
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from .db import dispose_engine, session_scope
from .security import check_auth_config, require_api_key

logger = logging.getLogger("cortex")

Hook = Callable[[], Awaitable[None]]


def _finite(value: Any) -> Any:
    """Replace NaN and infinity, which a JSON response cannot carry."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _finite(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_finite(item) for item in value]
    return value


def create_app(
    *,
    name: str,
    title: str,
    description: str,
    routers: Sequence[Tuple[APIRouter, str, str]],
    startup: Optional[Hook] = None,
    shutdown: Optional[Hook] = None,
) -> FastAPI:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        check_auth_config()
        if startup:
            await startup()
        try:
            yield
        finally:
            if shutdown:
                await shutdown()
            await dispose_engine()

    app = FastAPI(
        title=title, description=description, version="0.2.0", lifespan=lifespan
    )

    origins = [o for o in os.getenv("CORS_ALLOW_ORIGINS", "").split(",") if o]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    Instrumentator().instrument(app).expose(app)

    for router, prefix, tag in routers:
        app.include_router(
            router,
            prefix=prefix,
            tags=[tag],
            dependencies=[Depends(require_api_key)],
        )

    @app.exception_handler(IntegrityError)
    async def conflict(request: Request, exc: IntegrityError):
        logger.info("Integrity conflict on %s: %s", request.url.path, exc.orig)
        return JSONResponse(
            {"detail": "Resource already exists or conflicts with another write"},
            status_code=409,
        )

    @app.exception_handler(DBAPIError)
    async def bad_data(request: Request, exc: DBAPIError):
        # SQLSTATE class 22 is a data exception: out of range, too long, NUL.
        if not str(getattr(exc.orig, "sqlstate", "")).startswith("22"):
            raise exc
        logger.info("Unstorable value on %s: %s", request.url.path, exc.orig)
        return JSONResponse(
            {
                "detail": "A value is out of range, too long or has characters "
                "that cannot be stored"
            },
            status_code=422,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        # The default handler echoes the input, and fails on NaN or infinity.
        errors = _finite(jsonable_encoder(exc.errors()))
        return JSONResponse({"detail": errors}, status_code=422)

    @app.get("/health")
    async def health():
        return {"status": "ok", "service": name}

    @app.get("/ready")
    async def ready():
        try:
            async with session_scope() as db:
                await db.execute(text("SELECT 1"))
        except Exception as exc:
            logger.warning("Readiness check failed: %s", exc)
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ready", "service": name}

    return app


async def every(seconds: float, task: Hook) -> None:
    """Run `task` repeatedly until cancelled, surviving individual failures."""
    while True:
        await asyncio.sleep(seconds)
        try:
            await task()
        except Exception:
            logger.exception("Background task failed")


async def cancel(*tasks: Optional[asyncio.Task]) -> None:
    running = [task for task in tasks if task]
    for task in running:
        task.cancel()
    await asyncio.gather(*running, return_exceptions=True)

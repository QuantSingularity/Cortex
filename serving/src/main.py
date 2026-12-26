"""Cortex Serving: real time inference for deployed model versions."""

import asyncio
import logging

from cortex_common.db import session_scope
from cortex_common.service import cancel, create_app, every

from . import cache, repository
from .loader import ModelLoadError
from .routers import deployments, inference

logger = logging.getLogger("cortex.serving")


_refresher: asyncio.Task | None = None


async def _refresh() -> None:
    async with session_scope() as db:
        await repository.refresh_active_gauge(db)


async def shutdown() -> None:
    await cancel(_refresher)


async def startup() -> None:
    """Warm the cache from the deployments table, the source of truth."""
    global _refresher
    _refresher = asyncio.create_task(every(15, _refresh))
    async with session_scope() as db:
        active = await repository.active_deployments(db)
        await repository.refresh_active_gauge(db)
    for deployment in active:
        try:
            await cache.get(deployment)
        except ModelLoadError as exc:
            logger.error("Cannot load %s: %s", deployment.model_name, exc)


app = create_app(
    name="cortex-serving",
    title="Cortex Serving",
    description="Real time inference and deployment management",
    routers=[
        (inference.router, "/predict", "Inference"),
        (deployments.router, "/deployments", "Deployments"),
    ],
    startup=startup,
    shutdown=shutdown,
)

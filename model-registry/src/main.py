"""Cortex Model Registry: versions, stages, metrics and artifacts."""

import asyncio

from cortex_common.db import session_scope
from cortex_common.service import cancel, create_app, every

from .metrics import refresh_production_gauge
from .routers import artifacts, metrics, models, versions

_refresher: asyncio.Task | None = None


async def _refresh() -> None:
    async with session_scope() as db:
        await refresh_production_gauge(db)


async def startup() -> None:
    global _refresher
    await _refresh()
    # Other replicas change the data too.
    _refresher = asyncio.create_task(every(15, _refresh))


async def shutdown() -> None:
    await cancel(_refresher)


app = create_app(
    name="cortex-model-registry",
    title="Cortex Model Registry",
    description="Versioned model registry with metadata, metrics and artifacts",
    routers=[
        (models.router, "/models", "Models"),
        (versions.router, "/models", "Versions"),
        (metrics.router, "/models", "Metrics"),
        (artifacts.router, "/models", "Artifacts"),
    ],
    startup=startup,
    shutdown=shutdown,
)

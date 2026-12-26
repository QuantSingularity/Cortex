"""Cortex Drift Detection: KS and PSI on live feature distributions."""

import asyncio
import os

import httpx
import redis.asyncio as redis
from cortex_common.db import TRANSIENT_ERRORS
from cortex_common.kafka import consume_forever
from cortex_common.service import cancel, create_app
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from .monitor import DriftMonitor
from .routers import drift, reference
from .windows import RedisWindows

_consumer: asyncio.Task | None = None
_redis: redis.Redis | None = None


async def startup() -> None:
    global _consumer, _redis
    _redis = redis.from_url(
        os.getenv("REDIS_URL", "redis://redis:6379/0"), decode_responses=True
    )
    windows = RedisWindows(_redis, int(os.getenv("DRIFT_WINDOW_SIZE", "500")))
    _consumer = asyncio.create_task(
        consume_forever(
            "cortex-drift-detection",
            DriftMonitor(windows).handle,
            transient=(
                *TRANSIENT_ERRORS,
                RedisConnectionError,
                RedisTimeoutError,
                httpx.HTTPError,
            ),
        )
    )


async def shutdown() -> None:
    await cancel(_consumer)
    if _redis:
        await _redis.aclose()


app = create_app(
    name="cortex-drift-detection",
    title="Cortex Drift Detection",
    description="Drift detection with KS and PSI",
    routers=[
        (reference.router, "/reference", "Reference Distributions"),
        (drift.router, "/drift", "Drift Reports"),
    ],
    startup=startup,
    shutdown=shutdown,
)

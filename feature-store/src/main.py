"""Cortex Feature Store: Redis for online values, PostgreSQL for history."""

import asyncio

from cortex_common.db import TRANSIENT_ERRORS
from cortex_common.kafka import consume_forever
from cortex_common.service import create_app
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from .ingest import handle_message
from .online import close_redis
from .routers import feature_groups, features, online_store

_consumer: asyncio.Task | None = None


async def startup() -> None:
    global _consumer
    _consumer = asyncio.create_task(
        consume_forever(
            "cortex-feature-store",
            handle_message,
            transient=(*TRANSIENT_ERRORS, RedisConnectionError, RedisTimeoutError),
        )
    )


async def shutdown() -> None:
    if _consumer:
        _consumer.cancel()
        await asyncio.gather(_consumer, return_exceptions=True)
    await close_redis()


app = create_app(
    name="cortex-feature-store",
    title="Cortex Feature Store",
    description="Online and offline feature store",
    routers=[
        (feature_groups.router, "/feature-groups", "Feature Groups"),
        (features.router, "/features", "Features"),
        (online_store.router, "/online", "Online Store"),
    ],
    startup=startup,
    shutdown=shutdown,
)

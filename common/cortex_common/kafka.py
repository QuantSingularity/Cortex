"""Kafka consumption with commit-after-processing and a dead-letter topic.

A message is retried forever while the failure is transient (a dependency is
unreachable). Any other failure is retried a limited number of times. Messages
that are invalid, or keep failing, are copied to the dead-letter topic with the
reason in their headers, so they never block the partition.
"""

import asyncio
import logging
import os
from typing import Awaitable, Callable, Optional, Tuple, Type

from prometheus_client import Counter

from .events import InvalidEvent

logger = logging.getLogger("cortex.kafka")

Handler = Callable[[bytes], Awaitable[None]]
DeadLetter = Callable[[bytes, str, int], Awaitable[None]]

DEAD_LETTERS = Counter(
    "cortex_dead_letters_total", "Messages sent to the dead-letter topic", ["group"]
)

MAX_BACKOFF_SECONDS = 30.0


def feature_topic() -> str:
    return os.getenv("KAFKA_FEATURE_TOPIC", "cortex.features")


def dead_letter_topic() -> str:
    return os.getenv("KAFKA_DLQ_TOPIC", f"{feature_topic()}.dlq")


def max_attempts() -> int:
    return max(1, int(os.getenv("KAFKA_MAX_ATTEMPTS", "5")))


def is_transient(exc: BaseException, extra: Tuple[Type[BaseException], ...]) -> bool:
    """True when retrying later can succeed without changing the message."""
    if isinstance(exc, (ConnectionError, TimeoutError, OSError, *extra)):
        return True
    # SQLAlchemy marks errors caused by a dropped database connection.
    return bool(getattr(exc, "connection_invalidated", False))


async def process(
    raw: bytes,
    handler: Handler,
    dead_letter: DeadLetter,
    retry_seconds: float = 1.0,
    transient: Tuple[Type[BaseException], ...] = (),
) -> None:
    """Return once the message is handled or safely on the dead-letter topic."""
    attempts = 0
    delay = retry_seconds
    while True:
        try:
            await handler(raw)
            return
        except InvalidEvent as exc:
            logger.warning("Dead-lettering invalid event: %s", exc)
            await dead_letter(raw, f"invalid: {exc}", 1)
            return
        except Exception as exc:
            if not is_transient(exc, transient):
                attempts += 1
                if attempts >= max_attempts():
                    logger.error("Dead-lettering after %s attempts: %s", attempts, exc)
                    reason = f"{type(exc).__name__}: {exc}"
                    await dead_letter(raw, reason, attempts)
                    return
            logger.warning("Processing failed, retrying in %.1fs: %s", delay, exc)
            await asyncio.sleep(delay)
            delay = min(delay * 2, MAX_BACKOFF_SECONDS)


async def consume_forever(
    group_id: str,
    handler: Handler,
    retry_seconds: float = 1.0,
    transient: Tuple[Type[BaseException], ...] = (),
) -> None:
    from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

    servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:29092")
    while True:
        consumer = AIOKafkaConsumer(
            feature_topic(),
            bootstrap_servers=servers,
            group_id=group_id,
            enable_auto_commit=False,
            auto_offset_reset="earliest",
        )
        producer: Optional[AIOKafkaProducer] = None
        try:
            producer = AIOKafkaProducer(bootstrap_servers=servers, acks="all")
            await producer.start()
            await consumer.start()
            logger.info("Consuming %s as %s", feature_topic(), group_id)

            async def dead_letter(raw: bytes, reason: str, attempts: int) -> None:
                # A failure here propagates, so the offset is not committed.
                await producer.send_and_wait(
                    dead_letter_topic(),
                    raw,
                    headers=[
                        ("group", group_id.encode()),
                        ("reason", reason[:1000].encode("utf-8", "replace")),
                        ("attempts", str(attempts).encode()),
                    ],
                )
                DEAD_LETTERS.labels(group=group_id).inc()

            async for message in consumer:
                await process(
                    message.value, handler, dead_letter, retry_seconds, transient
                )
                await consumer.commit()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Kafka unavailable, retrying in 10s: %s", exc)
            await asyncio.sleep(10)
        finally:
            await consumer.stop()
            if producer:
                await producer.stop()

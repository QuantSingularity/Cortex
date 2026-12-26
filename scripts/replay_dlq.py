"""Republish dead-lettered events to the feature topic after fixing the cause.

    python scripts/replay_dlq.py --dry-run
    python scripts/replay_dlq.py

Both consumer groups receive replayed events. Feature history is idempotent for
events that carry a timestamp, so replaying them does not duplicate rows.
Offsets are committed, so each dead letter is replayed once. Needs aiokafka.
"""

import argparse
import asyncio
import os

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer


async def replay(dry_run: bool) -> int:
    servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    topic = os.getenv("KAFKA_FEATURE_TOPIC", "cortex.features")
    dead = os.getenv("KAFKA_DLQ_TOPIC", f"{topic}.dlq")
    consumer = AIOKafkaConsumer(
        dead,
        bootstrap_servers=servers,
        group_id="cortex-dlq-replay",
        enable_auto_commit=False,
        auto_offset_reset="earliest",
    )
    producer = AIOKafkaProducer(bootstrap_servers=servers, acks="all")
    await consumer.start()
    await producer.start()
    count = 0
    try:
        while batches := await consumer.getmany(timeout_ms=5000):
            for messages in batches.values():
                for message in messages:
                    headers = dict(message.headers)
                    print(
                        f"offset={message.offset} "
                        f"group={headers.get('group', b'').decode()} "
                        f"reason={headers.get('reason', b'').decode()[:200]}"
                    )
                    if not dry_run:
                        await producer.send_and_wait(topic, message.value)
                    count += 1
            if not dry_run:
                await consumer.commit()
    finally:
        await consumer.stop()
        await producer.stop()
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="only list")
    args = parser.parse_args()
    total = asyncio.run(replay(args.dry_run))
    print(f"{'Listed' if args.dry_run else 'Replayed'} {total} event(s)")

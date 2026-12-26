"""Validation and write path shared by the HTTP API and the Kafka consumer."""

import sys
from datetime import datetime
from typing import Any, Dict

import redis.asyncio as redis
from cortex_common.db import session_scope
from cortex_common.events import InvalidEvent, as_utc, parse_event
from cortex_common.models import FeatureDefinition, FeatureGroup, FeatureValue
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from . import online
from .metrics import FEATURE_WRITES, WRITE_LATENCY


class UnknownGroup(LookupError):
    pass


class InvalidFeatures(ValueError):
    pass


def _matches(dtype: str, value: Any) -> bool:
    if dtype == "bool":
        return isinstance(value, bool)
    if isinstance(value, bool):
        return False
    if dtype == "int":
        return isinstance(value, int) and -(2**63) <= value < 2**63
    if dtype == "float":
        # False for NaN, infinity and integers too large to become a float.
        largest = sys.float_info.max
        return isinstance(value, (int, float)) and -largest <= value <= largest
    return dtype == "string" and isinstance(value, str) and "\x00" not in value


def validate(definitions: Dict[str, str], features: Dict[str, Any]) -> None:
    unknown = sorted(set(features) - set(definitions))
    if unknown:
        raise InvalidFeatures(f"Undeclared features: {', '.join(unknown)}")
    wrong = [
        f"{name} (expected {definitions[name]})"
        for name, value in features.items()
        if not _matches(definitions[name], value)
    ]
    if wrong:
        raise InvalidFeatures(
            f"Wrong type or out of range for: {', '.join(sorted(wrong))}"
        )


async def write_features(
    db: AsyncSession,
    client: redis.Redis,
    group: str,
    entity_id: str,
    features: Dict[str, Any],
    event_time: datetime,
) -> int:
    with WRITE_LATENCY.time():
        exists = await db.scalar(
            select(FeatureGroup.id).where(FeatureGroup.name == group)
        )
        if exists is None:
            raise UnknownGroup(f"Feature group '{group}' not found")
        rows = await db.execute(
            select(FeatureDefinition.name, FeatureDefinition.dtype).where(
                FeatureDefinition.feature_group == group
            )
        )
        validate(dict(rows.all()), features)
        # A future value would outrank every real one until its time arrives.
        if event_time > online.latest_allowed():
            raise InvalidFeatures("event_timestamp is in the future")
        statement = insert(FeatureValue).values(
            [
                {
                    "feature_group": group,
                    "entity_id": entity_id,
                    "feature_name": name,
                    "feature_value": str(value),
                    "event_timestamp": event_time,
                }
                for name, value in features.items()
            ]
        )
        # A redelivered event changes nothing. A correction replaces the value.
        await db.execute(
            statement.on_conflict_do_update(
                index_elements=[
                    "feature_group",
                    "entity_id",
                    "feature_name",
                    "event_timestamp",
                ],
                set_={
                    "feature_value": statement.excluded.feature_value,
                    "created_at": statement.excluded.created_at,
                },
                where=FeatureValue.feature_value.is_distinct_from(
                    statement.excluded.feature_value
                ),
            )
        )
        await db.commit()
        await online.write(client, group, entity_id, features, event_time)
    FEATURE_WRITES.labels(feature_group=group).inc(len(features))
    return len(features)


async def handle_message(raw: bytes) -> None:
    event = parse_event(raw)
    async with session_scope() as db:
        try:
            await write_features(
                db,
                online.get_redis(),
                event.feature_group,
                event.entity_id,
                event.features,
                as_utc(event.event_timestamp),
            )
        except (UnknownGroup, InvalidFeatures) as exc:
            raise InvalidEvent(str(exc)) from exc

"""Publish feature events straight to Kafka for high throughput ingestion."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .exceptions import CortexError

logger = logging.getLogger("cortex.sdk.kafka")


class KafkaFeaturePublisher:
    """One message per entity, read by both the feature store and drift detection.

    Sends are asynchronous. `flush` and `close` raise CortexError if any
    message could not be delivered.
    """

    def __init__(
        self,
        bootstrap_servers: str,
        topic: str = "cortex.features",
        producer: Any = None,
    ):
        if producer is None:
            from kafka import KafkaProducer

            producer = KafkaProducer(
                bootstrap_servers=bootstrap_servers, acks="all", retries=3
            )
        self._producer = producer
        self._topic = topic
        self._pending: list = []

    def publish(
        self,
        model_name: Optional[str],
        feature_group: str,
        entity_id: str,
        features: Dict[str, Any],
        version: Optional[str] = None,
        event_timestamp: Optional[datetime] = None,
    ) -> None:
        """Queue one event. Without a version, drift detection compares against
        the model's production version."""
        event = {
            "feature_group": feature_group,
            "entity_id": entity_id,
            "features": features,
            "model_name": model_name,
            "version": version,
            "event_timestamp": (
                event_timestamp or datetime.now(timezone.utc)
            ).isoformat(),
        }
        self._pending.append(
            self._producer.send(
                self._topic,
                key=entity_id.encode("utf-8"),
                value=json.dumps(event, allow_nan=False).encode("utf-8"),
            )
        )

    def publish_batch(
        self,
        model_name: Optional[str],
        feature_group: str,
        records: List[Dict[str, Any]],
        version: Optional[str] = None,
    ) -> int:
        """Publish records of {entity_id, features} and return the number of
        feature values delivered."""
        for record in records:
            self.publish(
                model_name=model_name,
                feature_group=feature_group,
                entity_id=record["entity_id"],
                features=record["features"],
                version=version,
            )
        self.flush()
        return sum(len(record["features"]) for record in records)

    def flush(self) -> None:
        self._producer.flush()
        pending, self._pending = self._pending, []
        failed = [future for future in pending if future.failed()]
        if failed:
            raise CortexError(
                f"{len(failed)} of {len(pending)} events were not delivered: "
                f"{failed[0].exception}"
            )

    def close(self) -> None:
        try:
            self.flush()
        finally:
            self._producer.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

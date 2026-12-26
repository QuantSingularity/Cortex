"""SDK tests that need no running services."""

import json

import httpx
import pytest
from cortex_sdk import (
    CortexAuthError,
    CortexClient,
    CortexConfig,
    CortexConflictError,
    CortexError,
    CortexNotFoundError,
    CortexServiceError,
)
from cortex_sdk._http import segment
from cortex_sdk.exceptions import _raise_for_status
from cortex_sdk.kafka_publisher import KafkaFeaturePublisher


def test_default_urls():
    cfg = CortexConfig(base_url="http://cortex.example.com")
    assert cfg.feature_store_url == "http://cortex.example.com:8001"
    assert cfg.scheduler_url == "http://cortex.example.com:8005"


def test_api_key_is_read_from_env_and_not_printed(monkeypatch):
    monkeypatch.setenv("CORTEX_API_KEY", "super-secret-key-value")
    cfg = CortexConfig.from_env()
    assert "super-secret" not in repr(cfg)
    client = CortexClient(config=cfg)
    assert client.registry._headers == {"X-API-Key": "super-secret-key-value"}


@pytest.mark.parametrize(
    "status,error",
    [
        (401, CortexAuthError),
        (404, CortexNotFoundError),
        (409, CortexConflictError),
        (422, CortexError),
        (503, CortexServiceError),
    ],
)
def test_status_codes_map_to_errors(status, error):
    with pytest.raises(error) as info:
        _raise_for_status(httpx.Response(status, text="detail"))
    assert info.value.status_code == status


def test_path_segments_are_encoded():
    assert segment("a/../b?x") == "a%2F..%2Fb%3Fx"


def test_kafka_publisher_needs_bootstrap_servers():
    with pytest.raises(ValueError, match="kafka_bootstrap_servers"):
        CortexClient().kafka_publisher()


class _Future:
    def __init__(self, error=None):
        self.exception = error

    def failed(self):
        return self.exception is not None


class _Producer:
    def __init__(self, error=None):
        self.sent, self.error = [], error

    def send(self, topic, key, value):
        self.sent.append((topic, key, json.loads(value)))
        return _Future(self.error)

    def flush(self):
        pass

    def close(self):
        pass


def test_one_message_per_entity():
    producer = _Producer()
    publisher = KafkaFeaturePublisher("unused", producer=producer)
    records = [{"entity_id": "u1", "features": {"a": 1, "b": 2}}]
    assert publisher.publish_batch("m", "g", records) == 2
    ((topic, key, event),) = producer.sent
    assert (topic, key) == ("cortex.features", b"u1")
    assert event["features"] == {"a": 1, "b": 2} and event["version"] is None


def test_delivery_failures_are_not_silent():
    publisher = KafkaFeaturePublisher("unused", producer=_Producer(RuntimeError("x")))
    publisher.publish("m", "g", "u1", {"a": 1})
    with pytest.raises(CortexError, match="not delivered"):
        publisher.close()

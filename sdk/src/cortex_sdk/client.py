"""CortexClient: the single entry point of the SDK."""

from __future__ import annotations

from typing import Optional

import httpx

from .clients import DriftClient, SchedulerClient, ServingClient
from .config import CortexConfig
from .feature_store import FeatureStoreClient
from .model_registry import ModelRegistryClient


class CortexClient:
    """Unified client with `features`, `registry`, `serving`, `drift` and
    `scheduler` attributes.

    Pass `config` for full control. It takes precedence over `base_url` and
    `api_key`.
    """

    def __init__(
        self,
        base_url: str = "http://localhost",
        config: Optional[CortexConfig] = None,
        api_key: Optional[str] = None,
    ):
        cfg = config or CortexConfig(base_url=base_url, api_key=api_key)
        options = {"timeout": cfg.timeout, "api_key": cfg.api_key}
        self.features = FeatureStoreClient(cfg.feature_store_url, **options)
        self.registry = ModelRegistryClient(cfg.model_registry_url, **options)
        self.serving = ServingClient(cfg.serving_url, **options)
        self.drift = DriftClient(cfg.drift_detection_url, **options)
        self.scheduler = SchedulerClient(cfg.scheduler_url, **options)
        self._config = cfg

    def kafka_publisher(self, topic: str = "cortex.features"):
        """Publisher for high throughput feature ingestion."""
        if not self._config.kafka_bootstrap_servers:
            raise ValueError(
                "Set kafka_bootstrap_servers in CortexConfig or "
                "CORTEX_KAFKA_BOOTSTRAP_SERVERS env var."
            )
        from .kafka_publisher import KafkaFeaturePublisher

        return KafkaFeaturePublisher(self._config.kafka_bootstrap_servers, topic=topic)

    def health_check(self) -> dict:
        """Ping all services and return their status."""
        services = {
            "feature-store": self._config.feature_store_url,
            "model-registry": self._config.model_registry_url,
            "serving": self._config.serving_url,
            "drift-detection": self._config.drift_detection_url,
            "scheduler": self._config.scheduler_url,
        }
        results = {}
        for name, url in services.items():
            try:
                response = httpx.get(f"{url}/health", timeout=5)
                results[name] = (
                    "ok"
                    if response.status_code == 200
                    else f"error ({response.status_code})"
                )
            except (httpx.HTTPError, httpx.InvalidURL) as exc:
                results[name] = f"unreachable ({exc})"
        return results

    def __repr__(self) -> str:
        return f"CortexClient(base_url={self._config.base_url!r})"

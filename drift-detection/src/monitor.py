"""Collect live feature values from Kafka and check each full window."""

import logging
import os
import sys
import time
from typing import Awaitable, Callable, Dict, List, Optional, Tuple

import httpx
from cortex_common.db import session_scope
from cortex_common.events import parse_event
from cortex_common.security import service_headers

from .detector import KS_P_VALUE_THRESHOLD, PSI_HIGH_THRESHOLD
from .service import NoReference, notify_scheduler, run_check
from .windows import Key, RedisWindows

logger = logging.getLogger("cortex.drift.monitor")

_versions: Dict[str, Tuple[float, Optional[str]]] = {}


async def production_version(model_name: str) -> Optional[str]:
    """Version to compare against when an event does not name one."""
    cached = _versions.get(model_name)
    if cached and time.monotonic() - cached[0] < 60:
        return cached[1]
    registry = os.getenv("MODEL_REGISTRY_URL", "http://model-registry:8002")
    async with httpx.AsyncClient(timeout=5, headers=service_headers()) as client:
        response = await client.get(f"{registry}/models/{model_name}/production")
    if response.status_code not in (200, 404):
        response.raise_for_status()
    version = response.json()["version"] if response.status_code == 200 else None
    _versions[model_name] = (time.monotonic(), version)
    return version


async def check_window(key: Key, samples: List[float]) -> None:
    model_name, version, feature_name = key
    try:
        async with session_scope() as db:
            _, result = await run_check(
                db,
                model_name,
                version,
                feature_name,
                samples,
                KS_P_VALUE_THRESHOLD,
                PSI_HIGH_THRESHOLD,
            )
    except NoReference as exc:
        logger.info("Skipping drift check: %s", exc)
        return
    if result["drift_detected"]:
        await notify_scheduler(model_name, version, feature_name, result)


class DriftMonitor:
    def __init__(
        self,
        windows: RedisWindows,
        check: Callable[[Key, List[float]], Awaitable[None]] = check_window,
        resolve_version: Callable[[str], Awaitable[Optional[str]]] = production_version,
    ):
        self._windows = windows
        self._check = check
        self._resolve_version = resolve_version

    async def handle(self, raw: bytes) -> None:
        event = parse_event(raw)
        if not event.model_name:
            return
        version = event.version or await self._resolve_version(event.model_name)
        if not version:
            return
        for feature_name, value in event.features.items():
            largest = sys.float_info.max
            if not isinstance(value, (int, float)) or not -largest <= value <= largest:
                continue
            key = (event.model_name, version, feature_name)
            window = await self._windows.add(key, float(value))
            if window is None:
                continue
            try:
                await self._check(key, window)
            except Exception:
                logger.exception("Drift check failed for %s, keeping samples", key)
                await self._windows.restore(key, window)

import asyncio
import json
import random

import pytest
from src.detector import compute_psi, run_full_drift_check
from src.monitor import DriftMonitor


def _normal(mean, size, seed):
    rng = random.Random(seed)
    return [rng.gauss(mean, 80) for _ in range(size)]


def test_same_distribution_is_not_drift():
    result = run_full_drift_check(_normal(300, 2000, 1), _normal(300, 1000, 2))
    assert not result["drift_detected"]


def test_out_of_range_values_count():
    reference = _normal(300, 1000, 1)
    current = reference[:500] + [1e9] * 500
    assert compute_psi(reference, current)["drift_detected"]


@pytest.mark.parametrize(
    "reference,current",
    [
        ([0.0] * 950 + [1.0] * 50, [1.0] * 500),  # rare flag becomes universal
        ([0.0] * 500 + [1.0] * 500, [0.0] * 250 + [7.0] * 250),  # unseen value
        ([5.0] * 100, [6.0] * 100),  # constant feature changes
        # Mostly zeros with a long tail, then the zeros disappear.
        ([0.0] * 900 + [float(i) for i in range(1, 101)], [50.0] * 500),
    ],
)
def test_psi_detects_shifts_in_discrete_and_skewed_features(reference, current):
    assert compute_psi(reference, current)["drift_detected"]


def test_identical_binary_feature_scores_zero():
    values = [0.0] * 90 + [1.0] * 10
    assert compute_psi(values, values)["psi_score"] == 0


class _Windows:
    """In-memory stand-in for RedisWindows."""

    def __init__(self, size):
        self.size, self.data = size, {}

    async def add(self, key, value):
        window = self.data.setdefault(key, [])
        window.append(value)
        return self.data.pop(key) if len(window) >= self.size else None

    async def restore(self, key, values):
        self.data[key] = values + self.data.get(key, [])


def _event(amount):
    return json.dumps(
        {
            "model_name": "m",
            "feature_group": "g",
            "entity_id": "e",
            "features": {"amount": amount, "label": "text"},
        }
    ).encode()


async def _resolve(model_name):
    return "7"


def test_monitor_checks_each_full_window_and_keeps_failed_ones():
    checked = []

    async def check(key, samples):
        checked.append(samples)
        if len(checked) == 1:
            raise ConnectionError("database down")

    async def run():
        monitor = DriftMonitor(_Windows(3), check=check, resolve_version=_resolve)
        for amount in range(4):
            await monitor.handle(_event(amount))

    asyncio.run(run())
    assert checked == [[0.0, 1.0, 2.0], [0.0, 1.0, 2.0, 3.0]]

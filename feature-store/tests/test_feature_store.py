from datetime import datetime, timezone

import pytest
from src.ingest import InvalidFeatures, validate
from src.online import decode

DEFINITIONS = {"f": "float", "i": "int", "s": "string", "b": "bool"}


def test_valid_values_pass():
    validate(DEFINITIONS, {"f": 1, "i": 2, "s": "x", "b": False})


@pytest.mark.parametrize(
    "features",
    [
        {"i": "banana"},
        {"i": True},
        {"i": 1.5},
        {"f": float("nan")},
        {"s": 3},
        {"s": "a\x00b"},
        {"b": 0},
        {"f": None},
        {"undeclared": 1},
        {"i": 2**63},
        {"f": 10**400},
    ],
)
def test_invalid_values_are_rejected(features):
    with pytest.raises(InvalidFeatures):
        validate(DEFINITIONS, features)


def test_online_values_from_old_and_new_releases_decode():
    ts = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp() * 1e6)
    assert decode(f'{{"v": 3, "ts": {ts}}}') == 3
    assert decode("250.0") == 250.0
    assert decode('"x"') == "x"


def test_an_oversized_max_age_is_rejected():
    from src.schemas import TrainingDataRequest

    rows = [{"entity_id": "e", "timestamp": "2026-01-01T00:00:00Z"}]
    with pytest.raises(ValueError):
        TrainingDataRequest(rows=rows, max_age_seconds=10**20)

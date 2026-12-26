"""Bad input is a client error, and deleted data stays deleted."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest
import redis
from conftest import API_KEY
from cortex_sdk import CortexConflictError, CortexError

HEADERS = {"X-API-Key": API_KEY, "Content-Type": "application/json"}
HUGE = "1" + "0" * 400


def status_of(call):
    with pytest.raises(CortexError) as info:
        call()
    return info.value.status_code


def test_unstorable_values_are_client_errors(stack, client):
    client.registry.create_model("limits")
    client.registry.create_version("limits", "1", "mock://x", framework="mock")
    client.features.create_group("limits")
    client.features.add_feature_definition("limits", "f", "float")
    client.features.add_feature_definition("limits", "i", "int")

    push = ("feature-store", "/features/limits/push")
    training = ("feature-store", "/features/limits/training-data")
    models = ("model-registry", "/models/")
    metric = ("model-registry", "/models/limits/versions/1/metrics")
    posts = [
        (push, '{"entity_id":"e","features":{"f":%s}}' % HUGE),
        (push, '{"entity_id":"e","features":{"i":%s}}' % HUGE),
        (
            push,
            '{"entity_id":"e","features":{"i":1},'
            '"event_timestamp":"0001-01-01T00:00:00+12:00"}',
        ),
        (
            training,
            '{"rows":[{"entity_id":"e","timestamp":"2026-01-01T00:00:00Z"}],'
            '"max_age_seconds":100000000000000000000}',
        ),
        (("feature-store", "/feature-groups/"), '{"name":"n","tags":{"a":1e400}}'),
        (models, '{"name":"n","description":"a\\u0000"}'),
        (models, '{"name":"n","tags":{"a":NaN}}'),
        (metric, '{"metric_name":"a","metric_value":1e400}'),
        (metric, '{"metric_name":"a","metric_value":1,"step":99999999999999999999}'),
        (
            ("model-registry", "/models/limits/versions"),
            '{"version":"2","artifact_uri":"x","python_version":"%s"}' % ("3" * 40),
        ),
        (
            ("scheduler", "/jobs/trigger"),
            '{"model_name":"limits","metadata":{"a":NaN}}',
        ),
    ]
    for (service, path), body in posts:
        response = httpx.post(stack.url(service) + path, content=body, headers=HEADERS)
        assert response.status_code == 422, (path, body[:80], response.status_code)
    for service, path in [
        ("scheduler", "/jobs/99999999999999999999"),
        ("feature-store", "/features/limits/history?entity_id=%00"),
        ("model-registry", "/models/%00"),
    ]:
        response = httpx.get(stack.url(service) + path, headers=HEADERS)
        assert response.status_code == 422, (path, response.status_code)


def test_large_values_survive_a_drift_check(client):
    # Stored as JSONB, these come back as integers too large for NumPy.
    samples = [1e20 * n for n in range(1, 21)]
    client.drift.upload_reference("big_numbers", "1", "x", samples)
    reports = client.drift.check("big_numbers", "1", "x", samples)
    assert not any(report["drift_detected"] for report in reports)
    status = status_of(
        lambda: client.drift.check(
            "big_numbers", "1", "x", samples, psi_threshold=10**400
        )
    )
    assert status == 422


def test_future_events_are_rejected_and_cannot_pin_a_value(client, stack):
    client.features.create_group("clock")
    client.features.add_feature_definition("clock", "v", "int")
    now = datetime.now(timezone.utc)
    later = now + timedelta(days=365)
    status = status_of(
        lambda: client.features.push("clock", "e", {"v": 1}, event_timestamp=later)
    )
    assert status == 422
    assert client.features.get_history("clock", "e") == []

    # Small clock differences between machines are still accepted.
    ahead = now + timedelta(seconds=30)
    client.features.push("clock", "e", {"v": 2}, event_timestamp=ahead)

    # A value written by an earlier release must not block new ones forever.
    stored = '{"v": 9, "ts": %d}' % int(later.timestamp() * 1_000_000)
    online = redis.from_url(stack.env["REDIS_URL"])
    online.hset("cortex:fs:clock:old", "v", stored)
    client.features.push("clock", "old", {"v": 3})
    assert client.features.get("clock", ["old"])[0]["features"] == {"v": 3}


def test_impossible_schedules_are_rejected(client):
    client.registry.create_model("never")
    status = status_of(lambda: client.scheduler.schedule("never", "0 0 30 2 *"))
    assert status == 422
    assert "never" not in [s["model_name"] for s in client.scheduler.list_schedules()]


def test_deleting_a_model_leaves_nothing_behind(client, tmp_path):
    path = tmp_path / "model.joblib"
    path.write_bytes(b"first")
    shared = tmp_path / "shared.joblib"
    shared.write_bytes(b"shared")

    client.registry.create_model("retired")
    client.registry.upload_artifact("retired", path)
    kept = client.registry.upload_artifact("retired", shared)["artifact_uri"]
    client.registry.create_model("borrower")
    client.registry.create_version("borrower", "1", kept, framework="sklearn")
    client.registry.create_version("retired", "1", "mock://x", framework="mock")
    client.registry.log_metric("retired", "1", "auc", 0.9)
    client.scheduler.schedule("retired", "0 2 * * *")
    samples = [float(n) for n in range(50)]
    client.drift.upload_reference("retired", "1", "x", samples)
    client.drift.check("retired", "1", "x", samples)

    client.registry.delete_model("retired")
    client.registry.create_model("retired")

    assert "retired" not in [s["model_name"] for s in client.scheduler.list_schedules()]
    assert status_of(lambda: client.drift.check("retired", "1", "x", samples)) == 404
    assert client.drift.summary("retired") == []
    assert client.scheduler.list_jobs("retired") == []
    client.registry.upload_artifact("retired", path)  # the name is free again
    # The file another model registered is still there and cannot be replaced.
    with pytest.raises(CortexConflictError):
        client.registry.upload_artifact("retired", shared)
    client.registry.create_version("borrower", "2", kept, framework="sklearn")


def test_a_huge_model_input_is_a_client_error(stack, client, tmp_path):
    joblib = pytest.importorskip("joblib")
    linear = pytest.importorskip("sklearn.linear_model")
    model = linear.LogisticRegression().fit([[0.0], [1.0]], [0, 1])
    path = tmp_path / "tiny.joblib"
    joblib.dump(model, path)
    client.registry.create_model("tiny")
    uri = client.registry.upload_artifact("tiny", path)["artifact_uri"]
    client.registry.create_version(
        "tiny", "1", uri, framework="sklearn", feature_names=["a"]
    )
    client.serving.deploy("tiny", "1")
    response = httpx.post(
        stack.url("serving") + "/predict/tiny",
        content='{"features":[{"a":%s}]}' % HUGE,
        headers=HEADERS,
    )
    assert response.status_code == 422
    client.serving.undeploy("tiny")

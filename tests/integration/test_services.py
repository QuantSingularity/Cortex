import concurrent.futures
import os
import random
import time
from datetime import datetime, timezone

import httpx
import pytest
from cortex_sdk import CortexConflictError, CortexError, CortexNotFoundError


def wait_for(condition, timeout=60):
    deadline = time.monotonic() + timeout
    while True:
        result = condition()
        if result:
            return result
        assert time.monotonic() < deadline, "condition was not met in time"
        time.sleep(0.25)


def status_of(call):
    with pytest.raises(CortexError) as info:
        call()
    return info.value.status_code


def test_every_service_requires_the_api_key(stack):
    for service, path in [
        ("feature-store", "/feature-groups/"),
        ("model-registry", "/models/"),
        ("serving", "/deployments/"),
        ("drift-detection", "/reference/"),
        ("scheduler", "/jobs/"),
    ]:
        url = stack.url(service)
        assert httpx.get(url + path).status_code == 401
        wrong = {"X-API-Key": "wrong"}
        assert httpx.get(url + path, headers=wrong).status_code == 401
        assert httpx.get(url + "/health").status_code == 200


def test_feature_store(client):
    store = client.features
    store.create_group("strict")
    store.add_feature_definition("strict", "age", "int")
    with pytest.raises(CortexConflictError):
        store.add_feature_definition("strict", "age", "int")
    assert status_of(lambda: store.push("strict", "e", {"age": "banana"})) == 422
    assert status_of(lambda: store.push("strict", "e", {"nope": 1})) == 422
    assert status_of(lambda: store.push("strict", "e", {})) == 422
    assert status_of(lambda: store.push("missing", "e", {"age": 1})) == 404

    new = datetime(2026, 12, 1, tzinfo=timezone.utc)
    old = datetime(2020, 1, 1, tzinfo=timezone.utc)
    store.push("strict", "e", {"age": 2}, event_timestamp=new)
    store.push("strict", "e", {"age": 1}, event_timestamp=old)
    assert store.get("strict", ["e"])[0]["features"] == {"age": 2}
    assert len(store.get_history("strict", "e")) == 2

    store.delete_group("strict")
    assert store.get("strict", ["e"])[0]["features"] == {}


def test_concurrent_promotion_leaves_one_production_version(client):
    registry = client.registry
    for trial in range(5):
        name = f"race{trial}"
        registry.create_model(name)
        for version in range(8):
            registry.create_version(name, str(version), "mock://x", framework="mock")
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda v: registry.promote(name, str(v)), range(8)))
        assert len(registry.list_versions(name, stage="production")) == 1
    registry.update_version(name, "0", stage="production")
    assert registry.get_production(name)["version"] == "0"


def test_all_workers_agree_on_the_deployed_version(client, stack):
    client.registry.create_model("swap")
    for version in ("1", "2"):
        client.registry.create_version("swap", version, "mock://x", framework="mock")
    rows = [{"a": 1}]

    def answers():
        return {client.serving.predict("swap", rows)["version"] for _ in range(30)}

    client.serving.deploy("swap", "1")
    assert answers() == {"1"}
    client.serving.deploy("swap", "2")
    assert answers() == {"2"}
    assert status_of(lambda: client.registry.delete_model("swap")) == 409

    client.serving.undeploy("swap")
    for _ in range(30):
        with pytest.raises(CortexNotFoundError):
            client.serving.predict("swap", rows)
    stack.stop("serving")
    stack.start("serving")
    with pytest.raises(CortexNotFoundError):
        client.serving.predict("swap", rows)


def test_a_model_that_cannot_load_is_never_deployed(client):
    registry = client.registry
    registry.create_model("broken")
    registry.create_version("broken", "1", "mock://x", framework="mock")
    client.serving.deploy("broken", "1")
    status = status_of(
        lambda: registry.create_version(
            "broken", "2", "s3://models/x.json", framework="xgboost"
        )
    )
    assert status == 422
    registry.create_version("broken", "3", "mock://x")  # no framework
    assert status_of(lambda: client.serving.deploy("broken", "3")) == 422
    assert client.serving.predict("broken", [{"a": 1}])["version"] == "1"


def test_artifact_upload_is_immutable(client, tmp_path):
    client.registry.create_model("files")
    path = tmp_path / "model.joblib"
    path.write_bytes(b"not a model")
    stored = client.registry.upload_artifact("files", path)
    assert stored["artifact_uri"].startswith("file://")
    with pytest.raises(CortexConflictError):
        client.registry.upload_artifact("files", path)
    client.registry.create_version(
        "files", "1", stored["artifact_uri"], framework="sklearn"
    )
    assert status_of(lambda: client.serving.deploy("files", "1")) == 422


def test_retrain_promote_deploy_predict(client, stack):
    client.registry.create_model("fraud")
    job_id = client.scheduler.trigger("fraud")["job_id"]
    job = wait_for(
        lambda: (j := client.scheduler.get_job(job_id))["status"]
        in ("success", "failed")
        and j
    )
    assert job["status"] == "success", job["error_message"]
    version = job["metadata"]["new_version"]
    registered = client.registry.get_version("fraud", version)
    assert registered["stage"] == "staging" and registered["artifact_sha256"]
    client.registry.promote("fraud", version)
    client.serving.deploy("fraud", version)

    row = {"amount": 900.0, "age": 20, "hour": 23}
    shuffled = {"hour": 23, "amount": 900.0, "age": 20}
    first = client.serving.predict("fraud", [row], return_proba=True)
    second = client.serving.predict("fraud", [shuffled], return_proba=True)
    assert first["predictions"] == second["predictions"]
    assert first["predictions"][0][1] > 0.8 and not first["is_mock"]
    assert status_of(lambda: client.serving.predict("fraud", [{"amount": 1}])) == 422
    metrics = httpx.get(stack.url("model-registry") + "/metrics").text
    assert "cortex_models_in_production 0.0" not in metrics


def test_drift_triggers_exactly_one_retraining_job(client):
    rng = random.Random(1)
    client.registry.create_model("drifting")
    reference = [rng.gauss(300, 80) for _ in range(1000)]
    for _ in range(2):  # uploading again replaces the reference
        client.drift.upload_reference("drifting", "1", "amount", reference)
    shifted = [rng.gauss(700, 80) for _ in range(300)]
    for _ in range(3):
        reports = client.drift.check("drifting", "1", "amount", shifted)
        assert all(report["drift_detected"] for report in reports)
    wait_for(lambda: client.scheduler.list_jobs("drifting"))
    time.sleep(1)
    assert len(client.scheduler.list_jobs("drifting")) == 1
    assert client.scheduler.trigger("drifting", "drift")["status"] == "skipped"
    assert len(client.drift.summary("drifting")) == 2


def test_scheduler_validation(client):
    with pytest.raises(CortexNotFoundError):
        client.scheduler.trigger("does_not_exist")
    client.registry.create_model("nightly")
    for expression in ("every day", "99 2 * * *"):
        assert (
            status_of(lambda: client.scheduler.schedule("nightly", expression)) == 422
        )
    assert client.scheduler.list_schedules() == []
    client.scheduler.schedule("nightly", "0 2 * * 0")
    assert client.scheduler.list_schedules()[0]["cron_expr"] == "0 2 * * 0"
    client.scheduler.unschedule("nightly")
    assert client.scheduler.list_schedules() == []


@pytest.mark.skipif(
    not os.getenv("TEST_KAFKA_BOOTSTRAP"), reason="needs TEST_KAFKA_BOOTSTRAP"
)
def test_kafka_feeds_feature_store_and_drift_detection(client, stack):
    client.features.create_group("stream")
    client.features.add_feature_definition("stream", "amount", "float")
    client.registry.create_model("streaming")
    client.registry.create_version("streaming", "1", "mock://x", framework="mock")
    client.registry.promote("streaming", "1")
    reference = [float(i % 100) for i in range(1000)]
    client.drift.upload_reference("streaming", "1", "amount", reference)

    records = [
        {"entity_id": f"u{i}", "features": {"amount": 5000.0 + i}} for i in range(100)
    ]
    with client.kafka_publisher(stack.env["KAFKA_FEATURE_TOPIC"]) as publisher:
        # One bad record must not stop the ones behind it.
        publisher.publish("streaming", "no_such_group", "bad", {"x": "y"})
        assert publisher.publish_batch("streaming", "stream", records) == 100

    wait_for(lambda: client.features.get("stream", ["u99"])[0]["features"])
    reports = wait_for(lambda: client.drift.list_reports("streaming"))
    assert any(report["drift_detected"] for report in reports)

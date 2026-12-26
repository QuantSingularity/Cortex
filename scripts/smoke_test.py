"""End to end check of a running stack.

Needs the SDK, CORTEX_API_KEY, and a stack started with TRAINER_COMMAND set.
Kafka is checked too when CORTEX_KAFKA_BOOTSTRAP_SERVERS is set.
"""

import random
import time
import uuid

from cortex_sdk import CortexClient, CortexConfig, CortexError


def wait_for(label, condition, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = condition()
        except (CortexError, OSError) as exc:
            result, last = None, exc
        else:
            last = result
        if result:
            return result
        time.sleep(1)
    raise SystemExit(f"Timed out waiting for {label}: {last}")


def main() -> None:
    config = CortexConfig.from_env()
    client = CortexClient(config=config)
    wait_for(
        "services",
        lambda: all(state == "ok" for state in client.health_check().values()),
        timeout=240,
    )

    suffix = uuid.uuid4().hex[:6]
    group, model = f"smoke_features_{suffix}", f"smoke_model_{suffix}"

    client.features.create_group(group)
    for name, dtype in [("amount", "float"), ("age", "int"), ("hour", "int")]:
        client.features.add_feature_definition(group, name, dtype)
    row = {"amount": 250.0, "age": 34, "hour": 14}
    client.features.push(group, "u_001", row)
    assert client.features.get(group, ["u_001"])[0]["features"] == row

    client.registry.create_model(model)
    job_id = client.scheduler.trigger(model)["job_id"]
    job = wait_for(
        "training",
        lambda: (current := client.scheduler.get_job(job_id))["status"]
        in ("success", "failed")
        and current,
    )
    assert job["status"] == "success", job["error_message"]
    version = job["metadata"]["new_version"]

    client.registry.promote(model, version)
    client.serving.deploy(model, version)
    result = client.serving.predict(model, [row], return_proba=True)
    assert len(result["predictions"]) == 1 and not result["is_mock"]

    rng = random.Random(0)
    reference = [rng.gauss(300, 80) for _ in range(1000)]
    client.drift.upload_reference(model, version, "amount", reference)
    shifted = [rng.gauss(700, 120) for _ in range(300)]
    reports = client.drift.check(model, version, "amount", shifted)
    assert any(report["drift_detected"] for report in reports)

    if config.kafka_bootstrap_servers:
        with client.kafka_publisher() as publisher:
            publisher.publish(model, group, "u_kafka", row)
        wait_for(
            "Kafka ingestion",
            lambda: client.features.get(group, ["u_kafka"])[0]["features"] == row,
        )

    client.serving.undeploy(model)
    print("Smoke test passed")


if __name__ == "__main__":
    main()

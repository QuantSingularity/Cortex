"""Access roles, training data, S3, replicas and the dead-letter queue."""

import asyncio
import csv
import io
import json
import os
import random
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest
from conftest import API_KEY, BUCKET, READ_KEY, ROOT, WRITE_KEY
from cortex_sdk import CortexClient, CortexConfig
from test_services import status_of, wait_for

needs_kafka = pytest.mark.skipif(
    not os.getenv("TEST_KAFKA_BOOTSTRAP"), reason="needs TEST_KAFKA_BOOTSTRAP"
)


def client_with(stack, key):
    urls = {
        name: stack.url(service)
        for name, service in {
            "feature_store_url": "feature-store",
            "model_registry_url": "model-registry",
            "serving_url": "serving",
            "drift_detection_url": "drift-detection",
            "scheduler_url": "scheduler",
        }.items()
    }
    return CortexClient(config=CortexConfig(api_key=key, timeout=30, **urls))


async def query(stack, sql, *args):
    import asyncpg

    conn = await asyncpg.connect(stack.env["DATABASE_URL"])
    try:
        return await conn.fetch(sql, *args)
    finally:
        await conn.close()


def test_roles(client, stack):
    reader = client_with(stack, READ_KEY)
    writer = client_with(stack, WRITE_KEY)
    client.features.create_group("roles")
    client.features.add_feature_definition("roles", "a", "int")

    assert status_of(lambda: reader.features.push("roles", "e", {"a": 1})) == 403
    writer.features.push("roles", "e", {"a": 1})
    assert reader.features.get("roles", ["e"])[0]["features"] == {"a": 1}
    assert reader.registry.list_models() is not None
    assert status_of(lambda: reader.serving.predict("nothing", [{"a": 1}])) == 404

    for low in (reader, writer):
        assert status_of(lambda: low.registry.create_model("x")) == 403
        assert status_of(lambda: low.serving.deploy("x", "1")) == 403
        assert status_of(lambda: low.features.delete_group("roles")) == 403
        assert status_of(lambda: low.scheduler.schedule("x", "0 2 * * *")) == 403
    assert status_of(lambda: reader.scheduler.trigger("x")) == 403
    assert status_of(lambda: writer.scheduler.trigger("x")) == 404


def test_point_in_time_training_data(client):
    store = client.features
    store.create_group("history")
    store.add_feature_definition("history", "age", "int")
    store.add_feature_definition("history", "vip", "bool")
    day = [datetime(2026, 1, n, tzinfo=timezone.utc) for n in range(1, 11)]
    store.push("history", "u", {"age": 1, "vip": False}, event_timestamp=day[0])
    store.push("history", "u", {"age": 5}, event_timestamp=day[4])
    for _ in range(2):  # a redelivery adds nothing
        store.push("history", "u", {"age": 9}, event_timestamp=day[8])
    assert len(store.get_history("history", "u", "age")) == 3

    rows = [{"entity_id": "u", "timestamp": day[n]} for n in (2, 4, 9)]
    rows.append({"entity_id": "nobody", "timestamp": day[9]})
    result = store.get_training_data("history", rows)
    assert [r["features"]["age"] for r in result] == [1, 5, 9, None]
    assert result[0]["features"]["vip"] is False

    recent = store.get_training_data("history", rows[:1], max_age_seconds=3600)
    assert recent[0]["features"] == {"age": None, "vip": None}
    # The rows were written today, long after their event times.
    known = store.get_training_data("history", rows[:1], exclude_late_arrivals=True)
    assert known[0]["features"]["age"] is None
    assert (
        status_of(lambda: store.get_training_data("history", rows, ["missing"])) == 422
    )


def test_model_served_from_s3(client, stack):
    import boto3
    import joblib
    import pandas as pd
    from sklearn.linear_model import LogisticRegression

    frame = pd.DataFrame({"a": [0.0, 1.0, 2.0, 3.0]})
    buffer = io.BytesIO()
    joblib.dump(LogisticRegression().fit(frame, [0, 0, 1, 1]), buffer)
    s3 = boto3.client(
        "s3",
        endpoint_url=stack.env["S3_ENDPOINT_URL"],
        aws_access_key_id="test",
        aws_secret_access_key="test",
        region_name="us-east-1",
    )
    s3.put_object(Bucket=BUCKET, Key="models/m.joblib", Body=buffer.getvalue())

    client.registry.create_model("from_s3")
    uri = f"s3://{BUCKET}/models/m.joblib"
    client.registry.create_version("from_s3", "1", uri, framework="sklearn")
    client.serving.deploy("from_s3", "1")
    assert client.serving.predict("from_s3", [{"a": 3}])["predictions"] == [1]

    other = "s3://someone-elses-bucket/m.joblib"
    status = status_of(
        lambda: client.registry.create_version(
            "from_s3", "2", other, framework="sklearn"
        )
    )
    assert status == 422


def test_scheduler_replicas_run_each_schedule_once(client, stack):
    stack.add_replica("scheduler", "scheduler-2")
    try:
        client.registry.create_model("replicated")
        client.scheduler.schedule("replicated", "0 2 * * *")
        asyncio.run(
            query(
                stack,
                "UPDATE scheduled_triggers SET next_run_at = NOW() "
                "WHERE model_name = 'replicated'",
            )
        )
        wait_for(lambda: client.scheduler.list_jobs("replicated"))
        time.sleep(2)  # several more polls by both replicas
        jobs = client.scheduler.list_jobs("replicated")
        assert [job["trigger_type"] for job in jobs] == ["scheduled"]
        next_run = client.scheduler.list_schedules()[0]["next_run_at"]
        assert datetime.fromisoformat(next_run.replace("Z", "+00:00")).hour == 2

        # Starting another replica must not disturb running jobs.
        wait_for(
            lambda: client.scheduler.list_jobs("replicated")[0]["status"] == "success"
        )
    finally:
        stack.stop("scheduler-2")
        client.scheduler.unschedule("replicated")


def test_jobs_of_a_dead_scheduler_are_failed(client, stack):
    long_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    rows = asyncio.run(
        query(
            stack,
            "INSERT INTO retraining_jobs (model_name, trigger_type, status, "
            "triggered_at, heartbeat_at) VALUES ('ghost', 'manual', 'running', "
            "$1, $1) RETURNING id",
            long_ago,
        )
    )
    job = wait_for(
        lambda: (j := client.scheduler.get_job(rows[0]["id"]))["status"] == "failed"
        and j
    )
    assert "stopped" in job["error_message"]


def test_trainer_built_on_the_feature_store(client, stack, tmp_path):
    client.features.create_group("labelled")
    client.features.add_feature_definition("labelled", "amount", "float")
    rng = random.Random(3)
    start = datetime(2026, 2, 1, tzinfo=timezone.utc)
    labels = tmp_path / "labels.csv"
    with labels.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["entity_id", "timestamp", "label"])
        for i in range(80):
            seen = start + timedelta(hours=i)
            amount = rng.uniform(0, 100)
            client.features.push(
                "labelled", f"t{i}", {"amount": amount}, event_timestamp=seen
            )
            row = [f"t{i}", (seen + timedelta(minutes=5)).isoformat()]
            writer.writerow(row + [int(amount > 50)])

    env = {
        **stack.env,
        "TRAINING_LABELS_CSV": str(labels),
        "TRAINING_FEATURE_GROUP": "labelled",
        "FEATURE_STORE_URL": stack.url("feature-store"),
        "CORTEX_API_KEY": API_KEY,
        "CORTEX_OUTPUT_DIR": str(tmp_path),
    }
    script = ROOT / "scheduler" / "trainers" / "feature_store_trainer.py"
    subprocess.run([sys.executable, str(script)], env=env, check=True)
    result = json.loads((tmp_path / "result.json").read_text())
    assert result["metrics"]["auc"] > 0.95 and result["params"]["rows"] == 80


@needs_kafka
def test_bad_messages_are_dead_lettered_and_listed(client, stack):
    from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

    topic = stack.env["KAFKA_FEATURE_TOPIC"]
    servers = stack.env["KAFKA_BOOTSTRAP_SERVERS"]

    async def run():
        producer = AIOKafkaProducer(bootstrap_servers=servers)
        await producer.start()
        await producer.send_and_wait(topic, b"this is not json")
        await producer.stop()

        consumer = AIOKafkaConsumer(
            f"{topic}.dlq",
            bootstrap_servers=servers,
            auto_offset_reset="earliest",
        )
        await consumer.start()
        found = {}
        try:
            async with asyncio.timeout(60):
                async for message in consumer:
                    if message.value == b"this is not json":
                        headers = dict(message.headers)
                        found[headers["group"].decode()] = headers["reason"]
                        if len(found) == 2:
                            return found
        finally:
            await consumer.stop()

    found = asyncio.run(run())
    assert set(found) == {"cortex-feature-store", "cortex-drift-detection"}
    assert all(reason.startswith(b"invalid") for reason in found.values())
    listing = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "replay_dlq.py"), "--dry-run"],
        env=stack.env,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "group=cortex-feature-store" in listing.stdout


@needs_kafka
def test_drift_windows_survive_a_restart(client, stack):
    client.registry.create_model("durable")
    client.drift.upload_reference(
        "durable", "1", "amount", [float(i % 100) for i in range(1000)]
    )
    topic = stack.env["KAFKA_FEATURE_TOPIC"]
    with client.kafka_publisher(topic) as publisher:
        for i in range(60):
            publisher.publish(
                "durable", "stream", f"a{i}", {"amount": 900.0}, version="1"
            )

    import redis

    store = redis.from_url(stack.env["REDIS_URL"])
    key = "cortex:drift:durable:1:amount"
    wait_for(lambda: store.llen(key) == 60)
    stack.stop("drift-detection")
    stack.start("drift-detection")
    with client.kafka_publisher(topic) as publisher:
        for i in range(40):
            publisher.publish(
                "durable", "stream", f"b{i}", {"amount": 900.0}, version="1"
            )
    reports = wait_for(lambda: client.drift.list_reports("durable"))
    assert {r["sample_size"] for r in reports} == {100}

import asyncio
import hashlib
import json

import pytest
from cortex_common import artifacts, kafka, security
from cortex_common.events import InvalidEvent, as_utc, parse_event


def test_event_round_trip():
    event = parse_event(
        json.dumps({"feature_group": "g", "entity_id": "e", "features": {"a": 1}})
    )
    assert event.features == {"a": 1} and event.model_name is None


def test_event_from_old_sdk_is_accepted():
    event = parse_event(
        {
            "feature_group": "g",
            "entity_id": "e",
            "feature_name": "amount",
            "value": 5,
            "version": "latest",
        }
    )
    assert event.features == {"amount": 5} and event.version is None


@pytest.mark.parametrize(
    "raw", [b"not json", b"[1]", b"\xff", b'{"feature_group":"g","entity_id":"e"}']
)
def test_bad_events_are_rejected(raw):
    with pytest.raises(InvalidEvent):
        parse_event(raw)


def test_naive_timestamps_are_utc():
    event = parse_event(
        {
            "feature_group": "g",
            "entity_id": "e",
            "features": {"a": 1},
            "event_timestamp": "2026-01-01T00:00:00",
        }
    )
    assert as_utc(event.event_timestamp).utcoffset().total_seconds() == 0


async def _chunks(data):
    yield data


def test_artifacts_are_immutable_and_confined(tmp_path, monkeypatch):
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path / "store"))
    uri, digest = asyncio.run(artifacts.save_artifact(_chunks(b"abc"), "m", "a.bin"))
    assert artifacts.read_artifact(uri) == (b"abc", digest)
    assert digest == hashlib.sha256(b"abc").hexdigest()
    with pytest.raises(FileExistsError):
        asyncio.run(artifacts.save_artifact(_chunks(b"new"), "m", "a.bin"))
    assert artifacts.read_artifact(uri)[0] == b"abc"

    (tmp_path / "secret").write_text("x")
    for bad in (f"file://{tmp_path}/secret", "../secret", "s3://bucket/key"):
        with pytest.raises(artifacts.ArtifactError):
            artifacts.resolve_artifact(bad)
    with pytest.raises(artifacts.ArtifactError):
        artifacts.artifact_destination("..", "x")


def test_oversized_upload_leaves_nothing_behind(tmp_path, monkeypatch):
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path))
    monkeypatch.setenv("MAX_ARTIFACT_BYTES", "2")
    with pytest.raises(artifacts.ArtifactError):
        asyncio.run(artifacts.save_artifact(_chunks(b"abc"), "m", "a.bin"))
    assert list((tmp_path / "m").iterdir()) == []


@pytest.mark.parametrize("key", ["", "short"])
def test_services_refuse_to_start_without_a_key(monkeypatch, key):
    monkeypatch.delenv("CORTEX_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("CORTEX_API_KEY", key)
    with pytest.raises(RuntimeError):
        security.check_auth_config()


@pytest.fixture
def s3_store(monkeypatch):
    boto3 = pytest.importorskip("boto3")
    server = pytest.importorskip("moto.server").ThreadedMotoServer(
        port=0, verbose=False
    )
    server.start()
    host, port = server.get_host_and_port()
    endpoint = f"http://127.0.0.1:{port}"
    for name, value in {
        "ARTIFACT_STORE": "s3",
        "S3_BUCKET": "bucket",
        "S3_PREFIX": "cortex",
        "S3_ENDPOINT_URL": endpoint,
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
        "AWS_DEFAULT_REGION": "us-east-1",
    }.items():
        monkeypatch.setenv(name, value)
    boto3.client("s3", endpoint_url=endpoint).create_bucket(Bucket="bucket")
    yield
    server.stop()


def test_s3_uploads_are_immutable_and_confined(s3_store):
    assert not artifacts.artifact_exists("m", "a.bin")
    uri, digest = asyncio.run(artifacts.save_artifact(_chunks(b"abc"), "m", "a.bin"))
    assert uri == "s3://bucket/cortex/m/a.bin"
    assert artifacts.artifact_exists("m", "a.bin")
    assert artifacts.read_artifact(uri) == (b"abc", digest)
    with pytest.raises(FileExistsError):
        asyncio.run(artifacts.save_artifact(_chunks(b"new"), "m", "a.bin"))
    assert artifacts.read_artifact(uri)[0] == b"abc"
    for bad in ("s3://other/cortex/x", "s3://bucket/elsewhere/x"):
        with pytest.raises(artifacts.ArtifactError, match="outside"):
            artifacts.read_artifact(bad)


def test_roles_need_distinct_keys(monkeypatch):
    monkeypatch.delenv("CORTEX_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("CORTEX_API_KEY", "a" * 20)
    monkeypatch.setenv("CORTEX_READ_KEY", "a" * 20)
    monkeypatch.delenv("CORTEX_WRITE_KEY", raising=False)
    with pytest.raises(RuntimeError, match="own key"):
        security.check_auth_config()


def _run_process(failure, attempts_seen):
    async def handler(raw):
        attempts_seen.append(raw)
        if failure and (len(attempts_seen) <= failure[1]):
            raise failure[0]

    dead = []

    async def dead_letter(raw, reason, attempts):
        dead.append((raw, attempts))

    asyncio.run(kafka.process(b"m", handler, dead_letter, retry_seconds=0))
    return dead


def test_transient_failures_are_retried_beyond_the_limit(monkeypatch):
    monkeypatch.setenv("KAFKA_MAX_ATTEMPTS", "3")
    seen = []
    assert _run_process((ConnectionError("down"), 10), seen) == []
    assert len(seen) == 11


def test_persistent_failures_are_dead_lettered(monkeypatch):
    monkeypatch.setenv("KAFKA_MAX_ATTEMPTS", "3")
    seen = []
    assert _run_process((RuntimeError("bug"), 99), seen) == [(b"m", 3)]


def test_only_a_models_own_artifacts_are_listed_and_deleted(tmp_path, monkeypatch):
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path))
    monkeypatch.delenv("S3_BUCKET", raising=False)
    mine, _ = asyncio.run(artifacts.save_artifact(_chunks(b"abc"), "m", "a.bin"))
    other, _ = asyncio.run(artifacts.save_artifact(_chunks(b"abc"), "m2", "a.bin"))
    assert artifacts.model_artifacts("m") == [mine]
    assert artifacts.model_artifacts("..") == []
    assert artifacts.artifact_identity("m/a.bin") == artifacts.artifact_identity(mine)
    artifacts.delete_artifacts([mine, "file:///not/there"])
    assert artifacts.model_artifacts("m") == []
    assert artifacts.read_artifact(other)[0] == b"abc"


def test_s3_artifacts_of_a_model_can_be_removed(s3_store, tmp_path, monkeypatch):
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path))
    mine, _ = asyncio.run(artifacts.save_artifact(_chunks(b"abc"), "gone", "a.bin"))
    other, _ = asyncio.run(artifacts.save_artifact(_chunks(b"abc"), "stays", "a.bin"))
    assert artifacts.model_artifacts("gone") == [mine]
    artifacts.delete_artifacts([mine])
    assert artifacts.model_artifacts("gone") == []
    assert artifacts.read_artifact(other)[0] == b"abc"

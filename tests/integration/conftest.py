"""Start all five services as real processes against real backing stores.

Requires TEST_DATABASE_URL and TEST_REDIS_URL. Both are wiped. Set
TEST_KAFKA_BOOTSTRAP to also exercise the streaming path.
"""

import asyncio
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "common"), str(ROOT / "sdk" / "src")]

API_KEY = "integration-test-key-0123456789"  # gitleaks:allow (test fixture)
WRITE_KEY = "integration-write-key-0123456789"  # gitleaks:allow (test fixture)
READ_KEY = "integration-read-key-0123456789"  # gitleaks:allow (test fixture)
BUCKET = "cortex-artifacts"
SERVICES = [
    "feature-store",
    "model-registry",
    "serving",
    "drift-detection",
    "scheduler",
]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def _reset(database_url: str) -> None:
    import asyncpg
    from cortex_common.migrate import migrate

    conn = await asyncpg.connect(database_url)
    await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    await conn.close()
    await migrate(database_url)


class Stack:
    def __init__(self, env: dict, ports: dict, logs: Path):
        self.env, self.ports, self.logs = env, ports, logs
        self.processes: dict = {}

    def add_replica(self, service: str, name: str) -> None:
        """Run a second instance of a service under another name."""
        self.ports[name] = _free_port()
        self.start(name, directory=service)

    def url(self, service: str) -> str:
        return f"http://127.0.0.1:{self.ports[service]}"

    def start(self, service: str, directory: str | None = None) -> None:
        workers = "2" if service == "serving" else "1"
        log = (self.logs / f"{service}.log").open("a")
        self.processes[service] = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "src.main:app"]
            + ["--port", str(self.ports[service]), "--workers", workers],
            cwd=ROOT / (directory or service),
            env=self.env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        self._wait(service)

    def _wait(self, service: str) -> None:
        import httpx

        for _ in range(120):
            try:
                if httpx.get(f"{self.url(service)}/ready").status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.25)
        log = (self.logs / f"{service}.log").read_text()[-3000:]
        raise RuntimeError(f"{service} did not become ready:\n{log}")

    def stop(self, service: str) -> None:
        process = self.processes.pop(service, None)
        if process:
            process.terminate()
            process.wait(timeout=20)


@pytest.fixture(scope="session")
def stack(tmp_path_factory):
    database_url = os.getenv("TEST_DATABASE_URL")
    redis_url = os.getenv("TEST_REDIS_URL")
    if not database_url or not redis_url:
        pytest.skip("Set TEST_DATABASE_URL and TEST_REDIS_URL")

    import boto3
    import redis
    from moto.server import ThreadedMotoServer

    s3_port = _free_port()
    s3 = ThreadedMotoServer(port=s3_port, verbose=False)
    s3.start()
    s3_env = {
        "S3_BUCKET": BUCKET,
        "S3_ENDPOINT_URL": f"http://127.0.0.1:{s3_port}",
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
        "AWS_DEFAULT_REGION": "us-east-1",
    }
    boto3.client(
        "s3",
        endpoint_url=s3_env["S3_ENDPOINT_URL"],
        aws_access_key_id="test",
        aws_secret_access_key="test",
        region_name="us-east-1",
    ).create_bucket(Bucket=BUCKET)

    asyncio.run(_reset(database_url))
    redis.from_url(redis_url).flushdb()

    ports = {name: _free_port() for name in SERVICES}
    kafka = os.getenv("TEST_KAFKA_BOOTSTRAP")
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "common"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "DATABASE_URL": database_url,
        "REDIS_URL": redis_url,
        "CORTEX_API_KEY": API_KEY,
        "CORTEX_WRITE_KEY": WRITE_KEY,
        "CORTEX_READ_KEY": READ_KEY,
        **s3_env,
        "SCHEDULER_POLL_SECONDS": "0.5",
        "KAFKA_MAX_ATTEMPTS": "2",
        "CORTEX_AUTH_DISABLED": "false",
        "ARTIFACT_ROOT": str(tmp_path_factory.mktemp("artifacts")),
        "ALLOW_MOCK_MODELS": "true",
        "DRIFT_WINDOW_SIZE": "100",
        "DRIFT_COOLDOWN_SECONDS": "3600",
        "KAFKA_BOOTSTRAP_SERVERS": kafka or "127.0.0.1:1",
        "KAFKA_FEATURE_TOPIC": f"cortex.features.{uuid.uuid4().hex[:8]}",
        "TRAINER_COMMAND": (
            f"{sys.executable} {ROOT}/scheduler/trainers/example_trainer.py"
        ),
        "MODEL_REGISTRY_URL": f"http://127.0.0.1:{ports['model-registry']}",
        "SCHEDULER_URL": f"http://127.0.0.1:{ports['scheduler']}",
    }
    running = Stack(env, ports, tmp_path_factory.mktemp("logs"))
    try:
        for service in SERVICES:
            running.start(service)
        yield running
    finally:
        for service in list(running.processes):
            running.stop(service)
        s3.stop()


@pytest.fixture(scope="session")
def client(stack):
    from cortex_sdk import CortexClient, CortexConfig

    return CortexClient(
        config=CortexConfig(
            feature_store_url=stack.url("feature-store"),
            model_registry_url=stack.url("model-registry"),
            serving_url=stack.url("serving"),
            drift_detection_url=stack.url("drift-detection"),
            scheduler_url=stack.url("scheduler"),
            kafka_bootstrap_servers=stack.env["KAFKA_BOOTSTRAP_SERVERS"],
            api_key=API_KEY,
            timeout=30,
        )
    )

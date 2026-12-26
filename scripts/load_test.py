"""Measure throughput and latency of the hot paths on a running stack.

    CORTEX_API_KEY=... python scripts/load_test.py --concurrency 50 --seconds 20

Needs the SDK and a stack started with TRAINER_COMMAND set. It creates its own
feature group and model. Exits with status 1 if any request fails.
"""

import argparse
import asyncio
import random
import time
import uuid

import httpx
from cortex_sdk import CortexClient, CortexConfig


def setup(client: CortexClient) -> tuple:
    suffix = uuid.uuid4().hex[:6]
    group, model = f"load_features_{suffix}", f"load_model_{suffix}"
    client.features.create_group(group)
    for name, dtype in [("amount", "float"), ("age", "int"), ("hour", "int")]:
        client.features.add_feature_definition(group, name, dtype)
    client.registry.create_model(model)
    job_id = client.scheduler.trigger(model)["job_id"]
    while (job := client.scheduler.get_job(job_id))["status"] in (
        "pending",
        "running",
    ):
        time.sleep(1)
    if job["status"] != "success":
        raise SystemExit(f"Training failed: {job['error_message']}")
    version = job["metadata"]["new_version"]
    client.registry.promote(model, version)
    client.serving.deploy(model, version)
    return group, model


def row() -> dict:
    return {
        "amount": round(random.uniform(1, 900), 2),
        "age": random.randint(18, 80),
        "hour": random.randint(0, 23),
    }


async def run_phase(name, request, concurrency: int, seconds: float) -> int:
    latencies: list = []
    failures: list = []
    deadline = time.monotonic() + seconds

    async def worker(http: httpx.AsyncClient) -> None:
        while time.monotonic() < deadline:
            start = time.perf_counter()
            try:
                response = await request(http)
                if response.status_code >= 400:
                    failures.append(response.status_code)
            except httpx.HTTPError as exc:
                failures.append(type(exc).__name__)
            latencies.append((time.perf_counter() - start) * 1000)

    limits = httpx.Limits(max_connections=concurrency)
    started = time.monotonic()
    async with httpx.AsyncClient(timeout=30, limits=limits) as http:
        await asyncio.gather(*(worker(http) for _ in range(concurrency)))
    elapsed = time.monotonic() - started

    latencies.sort()

    def percentile(p: float) -> float:
        return latencies[min(len(latencies) - 1, int(p * len(latencies)))]

    print(
        f"{name:14s} {len(latencies) / elapsed:8.0f} req/s   "
        f"p50 {percentile(0.50):6.0f} ms   p95 {percentile(0.95):6.0f} ms   "
        f"p99 {percentile(0.99):6.0f} ms   errors {len(failures)}"
    )
    if failures:
        print(f"  first errors: {failures[:5]}")
    return len(failures)


async def run(config, group: str, model: str, args) -> int:
    headers = {"X-API-Key": config.api_key or ""}

    def post(url: str, body_of):
        return lambda http: http.post(url, json=body_of(), headers=headers)

    def entity() -> str:
        return f"u{random.randrange(1000)}"

    phases = {
        "feature push": post(
            f"{config.feature_store_url}/features/{group}/push",
            lambda: {"entity_id": entity(), "features": row()},
        ),
        "online read": post(
            f"{config.feature_store_url}/online/{group}/get",
            lambda: {"entity_ids": [entity()]},
        ),
        "predict": post(
            f"{config.serving_url}/predict/{model}",
            lambda: {"features": [row()]},
        ),
    }
    failures = 0
    for name, request in phases.items():
        failures += await run_phase(name, request, args.concurrency, args.seconds)
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--concurrency", type=int, default=50)
    parser.add_argument("--seconds", type=float, default=20)
    args = parser.parse_args()
    config = CortexConfig.from_env()
    group, model = setup(CortexClient(config=config))
    failures = asyncio.run(run(config, group, model, args))
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()

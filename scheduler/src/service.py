"""Retraining job lifecycle."""

import asyncio
import logging
import os
from datetime import timedelta
from typing import Any, Dict, Set

import httpx
from cortex_common.db import advisory_lock, session_scope
from cortex_common.models import RetrainingJob, utcnow
from cortex_common.security import service_headers
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .metrics import JOBS_RUNNING, RETRAINING_JOBS_TOTAL
from .trainer import TrainingOutput, train

logger = logging.getLogger("cortex.scheduler.jobs")

ACTIVE = ("pending", "running")
_tasks: Set[asyncio.Task] = set()


class JobActive(Exception):
    pass


class CoolingDown(Exception):
    pass


class UnknownModel(LookupError):
    pass


class RegistryUnavailable(Exception):
    pass


def _registry() -> str:
    return os.getenv("MODEL_REGISTRY_URL", "http://model-registry:8002")


async def ensure_model(model_name: str) -> None:
    try:
        async with httpx.AsyncClient(timeout=10, headers=service_headers()) as client:
            response = await client.get(f"{_registry()}/models/{model_name}")
    except httpx.HTTPError as exc:
        raise RegistryUnavailable("Model registry unavailable") from exc
    if response.status_code == 404:
        raise UnknownModel(f"Model '{model_name}' is not registered")
    if response.status_code != 200:
        raise RegistryUnavailable("Model registry returned an error")


async def create_job(
    db: AsyncSession, model_name: str, trigger_type: str, metadata: Dict[str, Any]
) -> RetrainingJob:
    await advisory_lock(db, f"job:{model_name}")
    active = await db.scalar(
        select(RetrainingJob.id).where(
            RetrainingJob.model_name == model_name,
            RetrainingJob.status.in_(ACTIVE),
        )
    )
    if active:
        raise JobActive(f"Job #{active} is already running for '{model_name}'")
    cooldown = int(os.getenv("DRIFT_COOLDOWN_SECONDS", "3600"))
    if trigger_type == "drift" and cooldown > 0:
        latest = await db.scalar(
            select(func.max(RetrainingJob.triggered_at)).where(
                RetrainingJob.model_name == model_name,
                RetrainingJob.trigger_type == "drift",
            )
        )
        if latest and utcnow() - latest < timedelta(seconds=cooldown):
            raise CoolingDown(f"'{model_name}' is within the drift cooldown")
    job = RetrainingJob(
        model_name=model_name,
        trigger_type=trigger_type,
        status="pending",
        metadata_=metadata,
    )
    db.add(job)
    await db.commit()
    return job


async def submit(
    model_name: str, trigger_type: str, metadata: Dict[str, Any]
) -> RetrainingJob:
    """Record a job and start it in the background."""
    await ensure_model(model_name)
    async with session_scope() as db:
        job = await create_job(db, model_name, trigger_type, metadata)
    task = asyncio.create_task(run_job(job.id, model_name, trigger_type, metadata))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return job


async def _register(
    model_name: str, version: str, trigger_type: str, output: TrainingOutput
) -> None:
    payload = {
        "version": version,
        "artifact_uri": output.artifact_uri,
        "artifact_sha256": output.artifact_sha256,
        "framework": output.framework,
        "feature_names": output.feature_names,
        "metrics": output.metrics,
        "params": output.params,
        "description": f"Retrained ({trigger_type})",
        "tags": {"trigger": trigger_type},
    }
    async with httpx.AsyncClient(timeout=30, headers=service_headers()) as client:
        response = await client.post(
            f"{_registry()}/models/{model_name}/versions", json=payload
        )
    if response.status_code != 201:
        raise RuntimeError(
            f"Registry rejected the new version: {response.status_code} {response.text}"
        )


async def _set_job(job_id: int, **values: Any) -> None:
    async with session_scope() as db:
        await db.execute(
            update(RetrainingJob).where(RetrainingJob.id == job_id).values(**values)
        )
        await db.commit()


async def _finish(job_id: int, status: str, **values: Any) -> None:
    await _set_job(job_id, status=status, completed_at=utcnow(), **values)
    RETRAINING_JOBS_TOTAL.labels(status=status).inc()


async def _heartbeat(job_id: int) -> None:
    while True:
        await asyncio.sleep(float(os.getenv("JOB_HEARTBEAT_SECONDS", "15")))
        try:
            await _set_job(job_id, heartbeat_at=utcnow())
        except Exception:
            logger.exception("Heartbeat of job #%s failed", job_id)


async def run_job(
    job_id: int, model_name: str, trigger_type: str, metadata: Dict[str, Any]
) -> None:
    """Train and register a new staging version. Promotion stays a human step."""
    JOBS_RUNNING.inc()
    heartbeat = asyncio.create_task(_heartbeat(job_id))
    try:
        await _set_job(job_id, status="running", started_at=utcnow())
        version = f"auto-{utcnow():%Y%m%d%H%M%S}-{job_id}"
        output = await train(model_name, trigger_type, version)
        await _register(model_name, version, trigger_type, output)
        await _finish(job_id, "success", metadata_={**metadata, "new_version": version})
        logger.info("Job #%s registered %s v%s", job_id, model_name, version)
    except asyncio.CancelledError:
        await _finish(job_id, "failed", error_message="interrupted by shutdown")
        raise
    except Exception as exc:
        logger.error("Job #%s failed: %s", job_id, exc)
        await _finish(job_id, "failed", error_message=str(exc))
    finally:
        heartbeat.cancel()
        JOBS_RUNNING.dec()


async def reap_dead_jobs() -> None:
    """Fail jobs whose scheduler replica stopped sending heartbeats."""
    stale = utcnow() - timedelta(seconds=int(os.getenv("JOB_STALE_SECONDS", "120")))
    async with session_scope() as db:
        await db.execute(
            update(RetrainingJob)
            .where(
                RetrainingJob.status.in_(ACTIVE),
                func.coalesce(RetrainingJob.heartbeat_at, RetrainingJob.triggered_at)
                < stale,
            )
            .values(
                status="failed",
                completed_at=utcnow(),
                error_message="scheduler stopped while the job was running",
            )
        )
        await db.commit()


async def cancel_running_jobs() -> None:
    for task in list(_tasks):
        task.cancel()
    await asyncio.gather(*_tasks, return_exceptions=True)

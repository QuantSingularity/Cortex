from datetime import datetime
from typing import Any, Dict, Literal, Optional

from cortex_common.db import get_db
from cortex_common.models import RetrainingJob, ScheduledTrigger
from cortex_common.security import Role, requires
from cortex_common.types import Name
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import schedules
from ..service import (
    CoolingDown,
    JobActive,
    RegistryUnavailable,
    UnknownModel,
    ensure_model,
    submit,
)

router = APIRouter()


class TriggerRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_name: Name
    trigger_type: Literal["manual", "drift", "scheduled"] = "manual"
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ScheduleRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_name: Name
    cron_expr: str = Field(..., max_length=64)


class JobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: int
    model_name: str
    trigger_type: str
    status: str
    triggered_at: datetime
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    error_message: Optional[str]
    metadata: Optional[Dict[str, Any]] = Field(None, validation_alias="metadata_")


@router.post("/trigger", status_code=202)
@requires(Role.WRITE)
async def trigger_retraining(body: TriggerRequest):
    """Start a retraining job in the background."""
    try:
        job = await submit(body.model_name, body.trigger_type, body.metadata)
    except UnknownModel as exc:
        raise HTTPException(404, str(exc)) from exc
    except RegistryUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except (JobActive, CoolingDown) as exc:
        if body.trigger_type == "drift":
            return {"status": "skipped", "message": str(exc)}
        raise HTTPException(409, str(exc)) from exc
    return {
        "status": "accepted",
        "job_id": job.id,
        "message": f"Retraining job queued for '{body.model_name}'",
    }


@router.post("/schedule", status_code=201)
async def create_schedule(body: ScheduleRequest):
    try:
        await ensure_model(body.model_name)
        await schedules.register(body.model_name, body.cron_expr)
    except UnknownModel as exc:
        raise HTTPException(404, str(exc)) from exc
    except RegistryUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, f"Invalid cron expression: {exc}") from exc
    return {
        "status": "scheduled",
        "model_name": body.model_name,
        "cron_expr": body.cron_expr,
    }


@router.get("/schedules")
async def list_schedules(db: AsyncSession = Depends(get_db)):
    rows = await db.scalars(
        select(ScheduledTrigger).order_by(ScheduledTrigger.model_name)
    )
    return [
        {
            "model_name": row.model_name,
            "cron_expr": row.cron_expr,
            "enabled": row.enabled,
            "next_run_at": row.next_run_at,
            "created_at": row.created_at,
        }
        for row in rows
    ]


@router.delete("/schedules/{model_name}", status_code=204)
async def delete_schedule(model_name: str):
    if not await schedules.remove(model_name):
        raise HTTPException(404, f"No schedule for '{model_name}'")


@router.get("/", response_model=list[JobResponse])
async def list_jobs(
    model_name: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = Query(50, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    query = select(RetrainingJob)
    if model_name:
        query = query.where(RetrainingJob.model_name == model_name)
    if status:
        query = query.where(RetrainingJob.status == status)
    result = await db.scalars(
        query.order_by(RetrainingJob.triggered_at.desc()).limit(limit)
    )
    return result.all()


@router.get("/{job_id}", response_model=JobResponse)
async def get_job(job_id: int, db: AsyncSession = Depends(get_db)):
    job = await db.get(RetrainingJob, job_id)
    if not job:
        raise HTTPException(404, f"Job #{job_id} not found")
    return job

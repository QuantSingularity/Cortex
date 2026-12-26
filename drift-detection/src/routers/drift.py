from cortex_common.db import get_db
from cortex_common.models import DriftReport
from cortex_common.security import Role, requires
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..schemas import DriftCheckRequest, DriftReportResponse
from ..service import NoReference, notify_scheduler, run_check

router = APIRouter()


@router.post("/check", response_model=list[DriftReportResponse], status_code=201)
@requires(Role.WRITE)
async def check_drift(
    body: DriftCheckRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Run KS and PSI for one feature against its stored reference."""
    try:
        reports, result = await run_check(
            db,
            body.model_name,
            body.version,
            body.feature_name,
            body.current_samples,
            body.ks_threshold,
            body.psi_threshold,
        )
    except NoReference as exc:
        raise HTTPException(404, str(exc)) from exc
    if result["drift_detected"]:
        background.add_task(
            notify_scheduler,
            body.model_name,
            body.version,
            body.feature_name,
            result,
        )
    return reports


@router.get("/reports", response_model=list[DriftReportResponse])
async def list_drift_reports(
    model_name: str | None = None,
    feature_name: str | None = None,
    drift_only: bool = False,
    limit: int = Query(100, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
):
    query = select(DriftReport)
    if model_name:
        query = query.where(DriftReport.model_name == model_name)
    if feature_name:
        query = query.where(DriftReport.feature_name == feature_name)
    if drift_only:
        query = query.where(DriftReport.drift_detected)
    result = await db.scalars(
        query.order_by(DriftReport.reported_at.desc()).limit(limit)
    )
    return result.all()


@router.get("/reports/summary")
async def drift_summary(model_name: str, db: AsyncSession = Depends(get_db)):
    """Latest result for each feature and test."""
    rows = await db.scalars(
        select(DriftReport)
        .where(DriftReport.model_name == model_name)
        .distinct(DriftReport.feature_name, DriftReport.test_type)
        .order_by(
            DriftReport.feature_name,
            DriftReport.test_type,
            DriftReport.reported_at.desc(),
        )
    )
    return [
        {
            "feature_name": row.feature_name,
            "test_type": row.test_type,
            "statistic": row.statistic,
            "drift_detected": row.drift_detected,
            "reported_at": row.reported_at,
        }
        for row in rows
    ]

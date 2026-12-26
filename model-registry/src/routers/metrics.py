from cortex_common.db import get_db
from cortex_common.models import ModelMetricsHistory
from cortex_common.security import Role, requires
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import repository
from ..schemas import MetricHistoryResponse, MetricLogRequest

router = APIRouter()


@router.post("/{model_name}/versions/{version}/metrics", status_code=201)
@requires(Role.WRITE)
async def log_metric(
    model_name: str,
    version: str,
    body: MetricLogRequest,
    db: AsyncSession = Depends(get_db),
):
    # The row lock stops concurrent writers from losing each other's metrics.
    target = await repository.get_version(db, model_name, version, lock=True)
    target.metrics = {**(target.metrics or {}), body.metric_name: body.metric_value}
    db.add(
        ModelMetricsHistory(model_name=model_name, version=version, **body.model_dump())
    )
    await db.commit()
    return {"status": "logged", "metric": body.metric_name, "value": body.metric_value}


@router.get(
    "/{model_name}/versions/{version}/metrics",
    response_model=list[MetricHistoryResponse],
)
async def get_metric_history(
    model_name: str,
    version: str,
    metric_name: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    query = select(ModelMetricsHistory).where(
        ModelMetricsHistory.model_name == model_name,
        ModelMetricsHistory.version == version,
    )
    if metric_name:
        query = query.where(ModelMetricsHistory.metric_name == metric_name)
    result = await db.scalars(query.order_by(ModelMetricsHistory.step))
    return result.all()

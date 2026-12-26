from cortex_common.db import get_db
from cortex_common.events import as_utc
from cortex_common.models import FeatureDefinition, FeatureValue
from cortex_common.security import Role, requires
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import online
from ..history import training_rows
from ..ingest import InvalidFeatures, UnknownGroup, write_features
from ..schemas import FeatureWriteRequest, TrainingDataRequest

router = APIRouter()


@router.post("/{group_name}/push", status_code=201)
@requires(Role.WRITE)
async def push_features(
    group_name: str,
    body: FeatureWriteRequest,
    db: AsyncSession = Depends(get_db),
):
    try:
        written = await write_features(
            db,
            online.get_redis(),
            group_name,
            body.entity_id,
            body.features,
            as_utc(body.event_timestamp),
        )
    except UnknownGroup as exc:
        raise HTTPException(404, str(exc)) from exc
    except InvalidFeatures as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"status": "ok", "entity_id": body.entity_id, "features_written": written}


@router.get("/{group_name}/history")
async def get_feature_history(
    group_name: str,
    entity_id: str,
    feature_name: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
):
    query = select(FeatureValue).where(
        FeatureValue.feature_group == group_name,
        FeatureValue.entity_id == entity_id,
    )
    if feature_name:
        query = query.where(FeatureValue.feature_name == feature_name)
    rows = await db.scalars(
        query.order_by(FeatureValue.event_timestamp.desc()).limit(limit)
    )
    return [
        {
            "feature_name": row.feature_name,
            "feature_value": row.feature_value,
            "event_timestamp": row.event_timestamp,
        }
        for row in rows
    ]


@router.post("/{group_name}/training-data")
@requires(Role.READ)
async def get_training_data(
    group_name: str,
    body: TrainingDataRequest,
    db: AsyncSession = Depends(get_db),
):
    """Feature values as they were at each row's timestamp."""
    definitions = await db.execute(
        select(FeatureDefinition.name, FeatureDefinition.dtype)
        .where(FeatureDefinition.feature_group == group_name)
        .order_by(FeatureDefinition.id)
    )
    dtypes = dict(definitions.all())
    if not dtypes:
        raise HTTPException(404, f"No features defined for group '{group_name}'")
    if body.feature_names:
        unknown = sorted(set(body.feature_names) - set(dtypes))
        if unknown:
            raise HTTPException(422, f"Undeclared features: {', '.join(unknown)}")
        dtypes = {name: dtypes[name] for name in body.feature_names}
    return await training_rows(
        db,
        group_name,
        dtypes,
        body.rows,
        body.max_age_seconds,
        body.exclude_late_arrivals,
    )

import random

from cortex_common.db import get_db
from cortex_common.models import ReferenceDistribution, utcnow
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..schemas import ReferenceResponse, ReferenceUploadRequest

router = APIRouter()

MAX_STORED_SAMPLES = 10_000


@router.post("/", response_model=ReferenceResponse, status_code=201)
async def upload_reference(
    body: ReferenceUploadRequest, db: AsyncSession = Depends(get_db)
):
    """Create or replace the baseline distribution of one feature."""
    samples = body.samples
    if len(samples) > MAX_STORED_SAMPLES:
        # A random subset stays representative when the input is sorted.
        samples = random.Random(0).sample(samples, MAX_STORED_SAMPLES)
    values = {
        "samples": samples,
        "sample_count": len(samples),
        "updated_at": utcnow(),
    }
    statement = (
        insert(ReferenceDistribution)
        .values(
            model_name=body.model_name,
            version=body.version,
            feature_name=body.feature_name,
            **values,
        )
        .on_conflict_do_update(
            index_elements=["model_name", "version", "feature_name"], set_=values
        )
        .returning(ReferenceDistribution)
    )
    reference = (await db.execute(statement)).scalar_one()
    await db.commit()
    return reference


@router.get("/", response_model=list[ReferenceResponse])
async def list_references(
    model_name: str | None = None, db: AsyncSession = Depends(get_db)
):
    query = select(ReferenceDistribution)
    if model_name:
        query = query.where(ReferenceDistribution.model_name == model_name)
    result = await db.scalars(query.order_by(ReferenceDistribution.created_at.desc()))
    return result.all()


@router.delete("/{model_name}/{version}/{feature_name}", status_code=204)
async def delete_reference(
    model_name: str,
    version: str,
    feature_name: str,
    db: AsyncSession = Depends(get_db),
):
    reference = await db.scalar(
        select(ReferenceDistribution).where(
            ReferenceDistribution.model_name == model_name,
            ReferenceDistribution.version == version,
            ReferenceDistribution.feature_name == feature_name,
        )
    )
    if not reference:
        raise HTTPException(404, "Reference distribution not found")
    await db.delete(reference)
    await db.commit()

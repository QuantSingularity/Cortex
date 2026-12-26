"""Queries and stage transitions shared by the routers."""

from cortex_common.models import ModelVersion, RegisteredModel, utcnow
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession


async def get_model(
    db: AsyncSession, name: str, *, lock: bool = False
) -> RegisteredModel:
    query = select(RegisteredModel).where(RegisteredModel.name == name)
    if lock:
        query = query.with_for_update()
    model = await db.scalar(query)
    if not model:
        raise HTTPException(404, f"Model '{name}' not found")
    return model


async def get_version(
    db: AsyncSession, name: str, version: str, *, lock: bool = False
) -> ModelVersion:
    query = select(ModelVersion).where(
        ModelVersion.model_name == name, ModelVersion.version == version
    )
    if lock:
        query = query.with_for_update()
    found = await db.scalar(query)
    if not found:
        raise HTTPException(404, f"Version '{version}' not found for model '{name}'")
    return found


async def make_production(db: AsyncSession, target: ModelVersion) -> None:
    """Archive the current production version and promote `target`.

    The caller must hold the row lock on the registered model, which serialises
    concurrent promotions. A partial unique index backs this up.
    """
    await db.execute(
        update(ModelVersion)
        .where(
            ModelVersion.model_name == target.model_name,
            ModelVersion.stage == "production",
            ModelVersion.id != target.id,
        )
        .values(stage="archived", updated_at=utcnow())
    )
    target.stage = "production"
    target.updated_at = utcnow()

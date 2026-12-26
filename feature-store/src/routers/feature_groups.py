from cortex_common.db import get_db
from cortex_common.models import FeatureDefinition, FeatureGroup, FeatureValue
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import online
from ..schemas import (
    FeatureDefinitionCreate,
    FeatureDefinitionResponse,
    FeatureGroupCreate,
    FeatureGroupResponse,
)

router = APIRouter()


async def _get_group(db: AsyncSession, name: str) -> FeatureGroup:
    group = await db.scalar(select(FeatureGroup).where(FeatureGroup.name == name))
    if not group:
        raise HTTPException(404, f"Feature group '{name}' not found")
    return group


@router.post("/", response_model=FeatureGroupResponse, status_code=201)
async def create_feature_group(
    body: FeatureGroupCreate, db: AsyncSession = Depends(get_db)
):
    if await db.scalar(select(FeatureGroup).where(FeatureGroup.name == body.name)):
        raise HTTPException(409, f"Feature group '{body.name}' already exists")
    group = FeatureGroup(**body.model_dump())
    db.add(group)
    await db.commit()
    return group


@router.get("/", response_model=list[FeatureGroupResponse])
async def list_feature_groups(db: AsyncSession = Depends(get_db)):
    result = await db.scalars(
        select(FeatureGroup).order_by(FeatureGroup.created_at.desc())
    )
    return result.all()


@router.get("/{name}", response_model=FeatureGroupResponse)
async def get_feature_group(name: str, db: AsyncSession = Depends(get_db)):
    return await _get_group(db, name)


@router.delete("/{name}", status_code=204)
async def delete_feature_group(name: str, db: AsyncSession = Depends(get_db)):
    """Delete the group with its definitions, history and online values."""
    group = await _get_group(db, name)
    await db.execute(delete(FeatureValue).where(FeatureValue.feature_group == name))
    await db.delete(group)
    await db.commit()
    await online.delete_group(online.get_redis(), name)


@router.post(
    "/{group_name}/features",
    response_model=FeatureDefinitionResponse,
    status_code=201,
)
async def add_feature_definition(
    group_name: str,
    body: FeatureDefinitionCreate,
    db: AsyncSession = Depends(get_db),
):
    await _get_group(db, group_name)
    duplicate = await db.scalar(
        select(FeatureDefinition.id).where(
            FeatureDefinition.feature_group == group_name,
            FeatureDefinition.name == body.name,
        )
    )
    if duplicate:
        raise HTTPException(409, f"Feature '{body.name}' already defined")
    definition = FeatureDefinition(feature_group=group_name, **body.model_dump())
    db.add(definition)
    await db.commit()
    return definition


@router.get("/{group_name}/features", response_model=list[FeatureDefinitionResponse])
async def list_feature_definitions(group_name: str, db: AsyncSession = Depends(get_db)):
    await _get_group(db, group_name)
    result = await db.scalars(
        select(FeatureDefinition).where(FeatureDefinition.feature_group == group_name)
    )
    return result.all()

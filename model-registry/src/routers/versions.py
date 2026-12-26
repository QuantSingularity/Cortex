import asyncio

from cortex_common.artifacts import ArtifactError, read_artifact
from cortex_common.db import get_db
from cortex_common.models import ModelVersion, utcnow
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import repository
from ..metrics import refresh_production_gauge
from ..schemas import ModelVersionCreate, ModelVersionResponse, ModelVersionUpdate

router = APIRouter()


async def _pin_artifact(body: ModelVersionCreate) -> None:
    """Record the digest of a stored artifact, and reject a wrong one."""
    if body.framework not in ("sklearn", "xgboost"):
        return
    try:
        _, digest = await asyncio.to_thread(read_artifact, body.artifact_uri)
    except ArtifactError as exc:
        raise HTTPException(422, str(exc)) from exc
    if body.artifact_sha256 and body.artifact_sha256 != digest:
        raise HTTPException(422, "artifact_sha256 does not match the stored artifact")
    body.artifact_sha256 = digest


@router.post(
    "/{model_name}/versions", response_model=ModelVersionResponse, status_code=201
)
async def create_version(
    model_name: str,
    body: ModelVersionCreate,
    db: AsyncSession = Depends(get_db),
):
    await repository.get_model(db, model_name)
    existing = await db.scalar(
        select(ModelVersion.id).where(
            ModelVersion.model_name == model_name,
            ModelVersion.version == body.version,
        )
    )
    if existing:
        raise HTTPException(
            409, f"Version '{body.version}' already exists for '{model_name}'"
        )
    await _pin_artifact(body)
    version = ModelVersion(model_name=model_name, stage="staging", **body.model_dump())
    db.add(version)
    await db.commit()
    return version


@router.get("/{model_name}/versions", response_model=list[ModelVersionResponse])
async def list_versions(
    model_name: str,
    stage: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    query = select(ModelVersion).where(ModelVersion.model_name == model_name)
    if stage:
        query = query.where(ModelVersion.stage == stage)
    result = await db.scalars(query.order_by(ModelVersion.created_at.desc()))
    return result.all()


@router.get("/{model_name}/versions/{version}", response_model=ModelVersionResponse)
async def get_version(
    model_name: str, version: str, db: AsyncSession = Depends(get_db)
):
    return await repository.get_version(db, model_name, version)


@router.patch("/{model_name}/versions/{version}", response_model=ModelVersionResponse)
async def update_version(
    model_name: str,
    version: str,
    body: ModelVersionUpdate,
    db: AsyncSession = Depends(get_db),
):
    await repository.get_model(db, model_name, lock=True)
    target = await repository.get_version(db, model_name, version, lock=True)
    updates = body.model_dump(exclude_none=True)
    stage = updates.pop("stage", None)
    for field, value in updates.items():
        setattr(target, field, value)
    if stage == "production":
        await repository.make_production(db, target)
    elif stage:
        target.stage = stage
    target.updated_at = utcnow()
    await db.commit()
    await refresh_production_gauge(db)
    return target


@router.post(
    "/{model_name}/versions/{version}/promote", response_model=ModelVersionResponse
)
async def promote_to_production(
    model_name: str, version: str, db: AsyncSession = Depends(get_db)
):
    """Promote a version, archiving the previous production version atomically."""
    await repository.get_model(db, model_name, lock=True)
    target = await repository.get_version(db, model_name, version)
    await repository.make_production(db, target)
    await db.commit()
    await refresh_production_gauge(db)
    return target


@router.get("/{model_name}/production", response_model=ModelVersionResponse)
async def get_production_version(model_name: str, db: AsyncSession = Depends(get_db)):
    found = await db.scalar(
        select(ModelVersion).where(
            ModelVersion.model_name == model_name,
            ModelVersion.stage == "production",
        )
    )
    if not found:
        raise HTTPException(404, f"No production version for model '{model_name}'")
    return found

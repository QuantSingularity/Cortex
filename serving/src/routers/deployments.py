import asyncio
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
from cortex_common.db import advisory_lock, get_db
from cortex_common.models import ModelDeployment, ModelVersion, utcnow
from cortex_common.security import service_headers
from cortex_common.types import Name, Version
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import cache, repository
from ..loader import ModelLoadError, load_model

logger = logging.getLogger("cortex.serving.deployments")
router = APIRouter()


class DeployRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_name: Name
    version: Version
    config: Dict[str, Any] = Field(default_factory=dict)


class DeployResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, protected_namespaces=())

    id: int
    model_name: str
    version: str
    artifact_uri: str
    framework: str
    feature_names: Optional[List[str]]
    is_active: bool
    deployed_at: datetime


async def _fetch_version(model_name: str, version: str) -> dict:
    registry = os.getenv("MODEL_REGISTRY_URL", "http://model-registry:8002")
    try:
        async with httpx.AsyncClient(timeout=10, headers=service_headers()) as client:
            response = await client.get(
                f"{registry}/models/{model_name}/versions/{version}"
            )
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Model registry unavailable") from exc
    if response.status_code == 404:
        raise HTTPException(404, f"Model '{model_name}' v{version} not in registry")
    if response.status_code != 200:
        raise HTTPException(502, "Model registry returned an error")
    return response.json()


@router.post("/", response_model=DeployResponse, status_code=201)
async def deploy_model(body: DeployRequest, db: AsyncSession = Depends(get_db)):
    """Load the version first, and switch traffic only if that succeeds."""
    info = await _fetch_version(body.model_name, body.version)
    try:
        model = await asyncio.to_thread(
            load_model,
            info.get("framework"),
            info["artifact_uri"],
            info.get("artifact_sha256"),
            info.get("feature_names"),
        )
    except ModelLoadError as exc:
        raise HTTPException(422, str(exc)) from exc

    await advisory_lock(db, f"deploy:{body.model_name}")
    still_registered = await db.scalar(
        select(ModelVersion.id).where(
            ModelVersion.model_name == body.model_name,
            ModelVersion.version == body.version,
        )
    )
    if not still_registered:
        raise HTTPException(404, f"Model '{body.model_name}' was just deleted")
    await db.execute(
        update(ModelDeployment)
        .where(ModelDeployment.model_name == body.model_name, ModelDeployment.is_active)
        .values(is_active=False, updated_at=utcnow())
    )
    deployment = ModelDeployment(
        model_name=body.model_name,
        version=body.version,
        artifact_uri=info["artifact_uri"],
        artifact_sha256=info.get("artifact_sha256"),
        feature_names=model.feature_names,
        framework=model.framework,
        is_active=True,
        config=body.config,
    )
    db.add(deployment)
    await db.commit()
    cache.put(deployment, model)
    await repository.refresh_active_gauge(db)
    logger.info("Deployed %s v%s", body.model_name, body.version)
    return deployment


@router.get("/", response_model=list[DeployResponse])
async def list_deployments(
    active_only: bool = True, db: AsyncSession = Depends(get_db)
):
    query = select(ModelDeployment)
    if active_only:
        query = query.where(ModelDeployment.is_active)
    result = await db.scalars(query.order_by(ModelDeployment.deployed_at.desc()))
    return result.all()


@router.delete("/{model_name}", status_code=204)
async def undeploy_model(model_name: str, db: AsyncSession = Depends(get_db)):
    await advisory_lock(db, f"deploy:{model_name}")
    deployment = await repository.active_deployment(db, model_name)
    if not deployment:
        raise HTTPException(404, f"No active deployment found for '{model_name}'")
    deployment.is_active = False
    deployment.updated_at = utcnow()
    await db.commit()
    cache.discard(model_name)
    await repository.refresh_active_gauge(db)

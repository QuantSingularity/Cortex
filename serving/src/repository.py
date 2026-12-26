from typing import List, Optional

from cortex_common.models import ModelDeployment
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .metrics import ACTIVE_MODELS


async def active_deployments(db: AsyncSession) -> List[ModelDeployment]:
    result = await db.scalars(select(ModelDeployment).where(ModelDeployment.is_active))
    return list(result)


async def active_deployment(
    db: AsyncSession, model_name: str
) -> Optional[ModelDeployment]:
    return await db.scalar(
        select(ModelDeployment).where(
            ModelDeployment.model_name == model_name, ModelDeployment.is_active
        )
    )


async def refresh_active_gauge(db: AsyncSession) -> None:
    ACTIVE_MODELS.set(len(await active_deployments(db)))

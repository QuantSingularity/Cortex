from cortex_common.models import ModelVersion
from prometheus_client import Gauge
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

MODELS_IN_PRODUCTION = Gauge(
    "cortex_models_in_production", "Model versions currently in the production stage"
)


async def refresh_production_gauge(db: AsyncSession) -> None:
    count = await db.scalar(
        select(func.count())
        .select_from(ModelVersion)
        .where(ModelVersion.stage == "production")
    )
    MODELS_IN_PRODUCTION.set(count or 0)

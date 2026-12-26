from datetime import datetime, timezone

from cortex_common.security import Role, requires
from fastapi import APIRouter

from .. import online
from ..metrics import FEATURE_READS
from ..schemas import FeatureReadRequest, FeatureReadResponse

router = APIRouter()


@router.post("/{group_name}/get", response_model=list[FeatureReadResponse])
@requires(Role.READ)
async def get_online_features(group_name: str, body: FeatureReadRequest):
    """Latest value of each feature for every requested entity."""
    rows = await online.read(online.get_redis(), group_name, body.entity_ids)
    FEATURE_READS.labels(feature_group=group_name).inc(len(body.entity_ids))
    now = datetime.now(timezone.utc)
    wanted = set(body.feature_names or [])
    return [
        FeatureReadResponse(
            entity_id=entity_id,
            features={k: v for k, v in row.items() if not wanted or k in wanted},
            retrieved_at=now,
        )
        for entity_id, row in zip(body.entity_ids, rows)
    ]

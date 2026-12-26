"""Per worker cache of loaded models, keyed by deployment id.

Which deployment is active is always read from the database, so every worker
and replica agrees. The cache only avoids reloading the same artifact.
"""

import asyncio
from typing import Dict, Tuple

from cortex_common.models import ModelDeployment

from .loader import LoadedModel, load_model

_loaded: Dict[str, Tuple[int, LoadedModel]] = {}
_locks: Dict[str, asyncio.Lock] = {}


def put(deployment: ModelDeployment, model: LoadedModel) -> None:
    _loaded[deployment.model_name] = (deployment.id, model)


def discard(model_name: str) -> None:
    _loaded.pop(model_name, None)


async def get(deployment: ModelDeployment) -> LoadedModel:
    name = deployment.model_name
    async with _locks.setdefault(name, asyncio.Lock()):
        cached = _loaded.get(name)
        if cached and cached[0] == deployment.id:
            return cached[1]
        model = await asyncio.to_thread(
            load_model,
            deployment.framework,
            deployment.artifact_uri,
            deployment.artifact_sha256,
            deployment.feature_names,
        )
        put(deployment, model)
        return model

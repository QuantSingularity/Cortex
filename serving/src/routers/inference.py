import asyncio
import hashlib
import json
import logging
import time
from typing import Any, Dict, List

from cortex_common.db import get_db
from cortex_common.models import PredictionLog
from cortex_common.security import Role, requires
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from .. import cache, repository
from ..loader import InvalidInput, ModelLoadError, ProbaUnsupported
from ..metrics import INFERENCE_LATENCY, PREDICTIONS_TOTAL

logger = logging.getLogger("cortex.serving.inference")
router = APIRouter()


class PredictRequest(BaseModel):
    features: List[Dict[str, Any]] = Field(..., min_length=1, max_length=10_000)
    return_proba: bool = False


class PredictResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_name: str
    version: str
    predictions: List[Any]
    latency_ms: float
    is_mock: bool


@router.post("/{model_name}", response_model=PredictResponse)
@requires(Role.READ)
async def predict(
    model_name: str, body: PredictRequest, db: AsyncSession = Depends(get_db)
):
    deployment = await repository.active_deployment(db, model_name)
    if not deployment:
        cache.discard(model_name)
        raise HTTPException(404, f"Model '{model_name}' is not deployed")
    version = deployment.version
    try:
        model = await cache.get(deployment)
    except ModelLoadError as exc:
        logger.error("Cannot load %s v%s: %s", model_name, version, exc)
        PREDICTIONS_TOTAL.labels(model_name, version, "error").inc()
        raise HTTPException(503, "The deployed model could not be loaded") from exc

    await db.commit()  # release the connection while the model runs

    status = "error"
    start = time.perf_counter()
    try:
        predictions = await asyncio.to_thread(
            model.predict, body.features, body.return_proba
        )
        status = "success"
    except ProbaUnsupported as exc:
        raise HTTPException(400, str(exc)) from exc
    except (InvalidInput, ValueError, TypeError, OverflowError) as exc:
        raise HTTPException(422, f"Invalid input: {exc}") from exc
    except Exception as exc:
        logger.exception("Inference failed for %s", model_name)
        raise HTTPException(500, "Inference failed") from exc
    finally:
        elapsed = time.perf_counter() - start
        PREDICTIONS_TOTAL.labels(model_name, version, status).inc()
        INFERENCE_LATENCY.labels(model_name, version).observe(elapsed)
        await _log(db, model_name, version, body.features, elapsed, status)

    return PredictResponse(
        model_name=model_name,
        version=version,
        predictions=predictions,
        latency_ms=round(elapsed * 1000, 2),
        is_mock=model.is_mock,
    )


async def _log(
    db: AsyncSession,
    model_name: str,
    version: str,
    features: list,
    elapsed: float,
    status: str,
) -> None:
    """Audit logging must never turn a good prediction into a failure."""
    try:
        payload = json.dumps(features, sort_keys=True).encode()
        db.add(
            PredictionLog(
                model_name=model_name,
                version=version,
                input_hash=hashlib.sha256(payload).hexdigest()[:16],
                latency_ms=int(elapsed * 1000),
                status=status,
            )
        )
        await db.commit()
    except Exception:
        logger.exception("Could not write the prediction log")


@router.get("/loaded", summary="List the models being served")
async def list_loaded(db: AsyncSession = Depends(get_db)):
    return [
        {"model_name": d.model_name, "version": d.version, "framework": d.framework}
        for d in await repository.active_deployments(db)
    ]

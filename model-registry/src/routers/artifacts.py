import asyncio

from cortex_common.artifacts import ArtifactError, artifact_exists, save_artifact
from cortex_common.db import get_db
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from .. import repository
from ..schemas import ArtifactResponse

router = APIRouter()


@router.put(
    "/{model_name}/artifacts/{filename}",
    response_model=ArtifactResponse,
    status_code=201,
)
async def upload_artifact(
    model_name: str,
    filename: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Store the raw request body as an immutable artifact of the model."""
    await repository.get_model(db, model_name)
    try:
        if await asyncio.to_thread(artifact_exists, model_name, filename):
            raise HTTPException(409, f"Artifact '{filename}' already exists")
        uri, digest = await save_artifact(request.stream(), model_name, filename)
    except FileExistsError as exc:
        raise HTTPException(409, f"Artifact '{filename}' already exists") from exc
    except ArtifactError as exc:
        raise HTTPException(422, str(exc)) from exc
    return ArtifactResponse(artifact_uri=uri, artifact_sha256=digest)

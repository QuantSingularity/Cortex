"""Model artifact storage: a shared local volume, or one S3 bucket.

Only files inside ARTIFACT_ROOT, or objects in the configured S3 bucket and
prefix, are ever read. Pickle based models are additionally pinned to the
SHA-256 recorded when the version was registered.

ARTIFACT_STORE chooses where new uploads go (`local` or `s3`). S3 is enabled by
S3_BUCKET, with optional S3_PREFIX and S3_ENDPOINT_URL. Credentials come from
the usual AWS variables or instance role.
"""

import asyncio
import hashlib
import logging
import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any, AsyncIterator, BinaryIO, Iterable, List, Tuple
from urllib.parse import unquote, urlparse

logger = logging.getLogger("cortex.artifacts")

_SAFE_PART = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


class ArtifactError(ValueError):
    pass


def artifact_root() -> Path:
    return Path(os.getenv("ARTIFACT_ROOT", "/artifacts")).resolve()


def max_artifact_bytes() -> int:
    return int(os.getenv("MAX_ARTIFACT_BYTES", str(512 * 1024 * 1024)))


def _use_s3_for_uploads() -> bool:
    store = os.getenv("ARTIFACT_STORE", "local").lower()
    if store not in ("local", "s3"):
        raise ArtifactError("ARTIFACT_STORE must be 'local' or 's3'")
    return store == "s3"


def _bucket() -> str:
    bucket = os.getenv("S3_BUCKET", "")
    if not bucket:
        raise ArtifactError("S3 storage is not configured. Set S3_BUCKET.")
    return bucket


def _prefix() -> str:
    prefix = os.getenv("S3_PREFIX", "").strip("/")
    return f"{prefix}/" if prefix else ""


def _s3() -> Any:
    try:
        import boto3
    except ImportError as exc:
        raise ArtifactError("S3 storage needs the boto3 package") from exc
    return boto3.client("s3", endpoint_url=os.getenv("S3_ENDPOINT_URL") or None)


def resolve_artifact(uri: str) -> Path:
    """Turn a file:// URI or a root-relative path into a path inside the root."""
    parsed = urlparse(uri)
    if parsed.scheme not in ("", "file"):
        raise ArtifactError(f"Unsupported artifact scheme '{parsed.scheme}'")
    if parsed.netloc:
        raise ArtifactError("Artifact URIs must use the form file:///absolute/path")
    root = artifact_root()
    path = Path(unquote(parsed.path))
    path = (path if path.is_absolute() else root / path).resolve()
    if not path.is_relative_to(root):
        raise ArtifactError("Artifact path is outside the artifact root")
    if not path.is_file():
        raise ArtifactError(f"Artifact not found: {uri}")
    return path


def _read_s3(uri: str) -> bytes:
    parsed = urlparse(uri)
    key = parsed.path.lstrip("/")
    if parsed.netloc != _bucket() or not key.startswith(_prefix()):
        raise ArtifactError("Artifact is outside the configured bucket and prefix")
    from botocore.exceptions import BotoCoreError, ClientError

    try:
        response = _s3().get_object(Bucket=parsed.netloc, Key=key)
        if response["ContentLength"] > max_artifact_bytes():
            raise ArtifactError("Artifact exceeds the size limit")
        return response["Body"].read()
    except (BotoCoreError, ClientError) as exc:
        raise ArtifactError(f"Cannot read {uri}: {exc}") from exc


def read_artifact(uri: str) -> Tuple[bytes, str]:
    """Return the content and its digest from a single read."""
    if urlparse(uri).scheme == "s3":
        data = _read_s3(uri)
    else:
        data = resolve_artifact(uri).read_bytes()
    return data, hashlib.sha256(data).hexdigest()


def artifact_destination(*parts: str) -> Path:
    if not parts or not all(_SAFE_PART.match(part) for part in parts):
        raise ArtifactError("Invalid artifact name")
    return artifact_root().joinpath(*parts)


def artifact_exists(*parts: str) -> bool:
    destination = artifact_destination(*parts)
    if not _use_s3_for_uploads():
        return destination.exists()
    from botocore.exceptions import ClientError

    try:
        _s3().head_object(Bucket=_bucket(), Key=_prefix() + "/".join(parts))
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            return False
        raise ArtifactError(f"Cannot reach the artifact bucket: {exc}") from exc
    return True


def artifact_identity(uri: str) -> str:
    """One spelling per artifact, so that two URIs can be compared."""
    if urlparse(uri).scheme == "s3":
        return uri
    try:
        return str(resolve_artifact(uri))
    except ArtifactError:
        return uri


def _list_s3(model_name: str) -> List[str]:
    try:
        from botocore.exceptions import BotoCoreError, ClientError

        folder = f"{_prefix()}{model_name}/"
        pages = (
            _s3()
            .get_paginator("list_objects_v2")
            .paginate(Bucket=_bucket(), Prefix=folder, Delimiter="/")
        )
        return [
            f"s3://{_bucket()}/{item['Key']}"
            for page in pages
            for item in page.get("Contents", [])
            if _SAFE_PART.match(item["Key"][len(folder) :])
        ]
    except (ImportError, ArtifactError, BotoCoreError, ClientError) as exc:
        logger.warning("Cannot list the S3 artifacts of %s: %s", model_name, exc)
        return []


def model_artifacts(model_name: str) -> List[str]:
    """URIs of the files stored in a model's own folder, locally and in S3."""
    try:
        folder = artifact_destination(model_name)
    except ArtifactError:
        return []  # a name from an earlier release that cannot be a folder
    found = []
    if folder.is_dir():
        found = [
            path.as_uri()
            for path in folder.iterdir()
            if _SAFE_PART.match(path.name) and path.is_file()
        ]
    if os.getenv("S3_BUCKET"):
        found += _list_s3(model_name)
    return found


def delete_artifacts(uris: Iterable[str]) -> None:
    """Best effort: a file that cannot be removed is logged and left."""
    for uri in uris:
        try:
            if urlparse(uri).scheme == "s3":
                bucket, _, key = uri.removeprefix("s3://").partition("/")
                _s3().delete_object(Bucket=bucket, Key=key)
            else:
                resolve_artifact(uri).unlink(missing_ok=True)
        except Exception:
            logger.warning("Could not delete %s", uri, exc_info=True)


async def _spool(chunks: AsyncIterator[bytes], handle: BinaryIO) -> str:
    """Write the stream to `handle`, enforce the limits and return the digest."""
    digest = hashlib.sha256()
    size = 0
    async for chunk in chunks:
        size += len(chunk)
        if size > max_artifact_bytes():
            raise ArtifactError("Artifact exceeds the size limit")
        digest.update(chunk)
        handle.write(chunk)
    if size == 0:
        raise ArtifactError("Artifact is empty")
    handle.flush()
    return digest.hexdigest()


def _put_new_object(handle: BinaryIO, key: str) -> None:
    from botocore.exceptions import BotoCoreError, ClientError

    handle.seek(0)
    try:
        # The condition makes the write fail if the object already exists.
        _s3().put_object(Bucket=_bucket(), Key=key, Body=handle, IfNoneMatch="*")
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] in (409, 412):
            raise FileExistsError(key) from exc
        raise ArtifactError(f"Upload failed: {exc}") from exc
    except BotoCoreError as exc:
        raise ArtifactError(f"Upload failed: {exc}") from exc


async def save_artifact(chunks: AsyncIterator[bytes], *parts: str) -> Tuple[str, str]:
    """Stream to a new artifact. Existing artifacts are never overwritten."""
    destination = artifact_destination(*parts)
    if _use_s3_for_uploads():
        key = _prefix() + "/".join(parts)
        with tempfile.TemporaryFile() as handle:
            digest = await _spool(chunks, handle)
            await asyncio.to_thread(_put_new_object, handle, key)
        return f"s3://{_bucket()}/{key}", digest

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".upload-{uuid.uuid4().hex}")
    try:
        with temporary.open("wb") as handle:
            digest = await _spool(chunks, handle)
        # A hard link fails if the destination exists, unlike a rename.
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination.as_uri(), digest

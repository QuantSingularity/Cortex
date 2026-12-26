"""Run the configured training command and store what it produces.

Contract: TRAINER_COMMAND is executed with CORTEX_MODEL_NAME,
CORTEX_TRIGGER_TYPE and CORTEX_OUTPUT_DIR set. It must write result.json into
the output directory:

    {"artifact_file": "model.joblib", "framework": "sklearn",
     "metrics": {"auc": 0.91}, "params": {}, "feature_names": null}
"""

import asyncio
import json
import os
import shlex
import tempfile
from pathlib import Path
from typing import AsyncIterator, Dict, List, Literal, Optional

from cortex_common.artifacts import save_artifact
from pydantic import BaseModel, ValidationError


class TrainingError(Exception):
    pass


class TrainerResult(BaseModel):
    artifact_file: str
    framework: Literal["sklearn", "xgboost"]
    metrics: Dict[str, float] = {}
    params: dict = {}
    feature_names: Optional[List[str]] = None


class TrainingOutput(TrainerResult):
    artifact_uri: str
    artifact_sha256: str


async def _chunks(path: Path) -> AsyncIterator[bytes]:
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            yield chunk


async def _run(command: List[str], env: Dict[str, str], timeout: float) -> None:
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            env=env,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise TrainingError(f"Could not start the trainer: {exc}") from exc
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except asyncio.TimeoutError as exc:
        raise TrainingError(f"Trainer exceeded {timeout:.0f}s") from exc
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode:
        tail = stderr.decode(errors="replace")[-2000:]
        raise TrainingError(f"Trainer exited with {process.returncode}: {tail}")


async def train(model_name: str, trigger_type: str, version: str) -> TrainingOutput:
    command = shlex.split(os.getenv("TRAINER_COMMAND", ""))
    if not command:
        raise TrainingError("No trainer configured. Set TRAINER_COMMAND.")

    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory).resolve()
        env = {
            **os.environ,
            "CORTEX_MODEL_NAME": model_name,
            "CORTEX_TRIGGER_TYPE": trigger_type,
            "CORTEX_OUTPUT_DIR": str(output),
        }
        await _run(command, env, float(os.getenv("TRAINER_TIMEOUT_SECONDS", "3600")))
        try:
            raw = json.loads((output / "result.json").read_text(encoding="utf-8"))
            result = TrainerResult.model_validate(raw)
        except (OSError, json.JSONDecodeError, ValidationError) as exc:
            raise TrainingError(f"Invalid or missing result.json: {exc}") from exc

        artifact = (output / result.artifact_file).resolve()
        if not artifact.is_relative_to(output) or not artifact.is_file():
            raise TrainingError("artifact_file must name a file in the output folder")
        uri, digest = await save_artifact(
            _chunks(artifact), model_name, f"{version}{artifact.suffix}"
        )
    return TrainingOutput(
        **result.model_dump(), artifact_uri=uri, artifact_sha256=digest
    )

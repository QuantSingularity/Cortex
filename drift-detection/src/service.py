"""Run a drift check, persist the reports and notify the scheduler."""

import logging
import os
from typing import List, Tuple

import httpx
from cortex_common.models import DriftReport, ReferenceDistribution
from cortex_common.security import service_headers
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .detector import run_full_drift_check
from .metrics import DRIFT_ALERTS_TOTAL, DRIFT_SCORE_GAUGE

logger = logging.getLogger("cortex.drift")


class NoReference(LookupError):
    pass


async def run_check(
    db: AsyncSession,
    model_name: str,
    version: str,
    feature_name: str,
    samples: List[float],
    ks_threshold: float,
    psi_threshold: float,
) -> Tuple[List[DriftReport], dict]:
    reference = await db.scalar(
        select(ReferenceDistribution).where(
            ReferenceDistribution.model_name == model_name,
            ReferenceDistribution.version == version,
            ReferenceDistribution.feature_name == feature_name,
        )
    )
    if not reference:
        raise NoReference(
            f"No reference distribution for {model_name} v{version} "
            f"feature '{feature_name}'. Upload one first via POST /reference/"
        )

    # JSONB returns large numbers such as 1e20 as integers, which NumPy rejects.
    baseline = [float(value) for value in reference.samples]
    result = run_full_drift_check(baseline, samples, ks_threshold, psi_threshold)
    reports = []
    for test_type in ("ks", "psi"):
        outcome = result[test_type]
        reports.append(
            DriftReport(
                model_name=model_name,
                version=version,
                feature_name=feature_name,
                test_type=test_type,
                statistic=outcome["statistic"],
                p_value=outcome.get("p_value"),
                psi_score=outcome.get("psi_score"),
                drift_detected=outcome["drift_detected"],
                threshold=outcome["threshold"],
                sample_size=result["sample_size"],
            )
        )
        DRIFT_SCORE_GAUGE.labels(model_name, feature_name, test_type).set(
            outcome["statistic"]
        )
    db.add_all(reports)
    await db.commit()
    if result["drift_detected"]:
        DRIFT_ALERTS_TOTAL.labels(model_name, feature_name).inc()
    return reports, result


async def notify_scheduler(
    model_name: str, version: str, feature_name: str, result: dict
) -> None:
    """Ask for retraining. The reports are already saved if this fails."""
    url = os.getenv("SCHEDULER_URL", "http://scheduler:8005")
    payload = {
        "model_name": model_name,
        "trigger_type": "drift",
        "metadata": {
            "version": version,
            "feature_name": feature_name,
            "ks_drift": result["ks"]["drift_detected"],
            "psi_drift": result["psi"]["drift_detected"],
        },
    }
    try:
        async with httpx.AsyncClient(timeout=5, headers=service_headers()) as client:
            response = await client.post(f"{url}/jobs/trigger", json=payload)
        if response.status_code >= 400:
            logger.warning(
                "Scheduler refused drift trigger: %s %s",
                response.status_code,
                response.text,
            )
    except httpx.HTTPError as exc:
        logger.warning("Scheduler unavailable: %s", exc)
